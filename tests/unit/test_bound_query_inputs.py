from copy import deepcopy
from types import SimpleNamespace
import sys

import pytest
import yaml

from decision_layer.core.models import Column, DataInput, Dataset, MethodManifest, PlanStep, ProviderCapabilities, QueryProvenance, RoleSpec, SemanticCatalog, SemanticObject
from decision_layer.methods.context import ExecutionContext, Refused, Scope
from decision_layer.methods.function.inputs import query_inputs
from decision_layer.methods.function.pairs import query_bound_pairs
from decision_layer.methods.input_contracts import check_query_inputs
from decision_layer.methods.loading import configured_registry
from decision_layer.methods.plain import PlainPythonMethod, register_source
from decision_layer.methods.registry import InvalidBinding, MethodRegistry
from decision_layer.methods.skills import SkillMethod
from decision_layer.recipes.input_contracts import check_recorded_result_inputs

MODEL = "cube://local/observations"


@pytest.fixture
def catalog():
    members = {
        "observed": ("time_dimension", "time"), "processed": ("time_dimension", "time"),
        "lookup": ("dimension", "string"), "group": ("dimension", "string"),
        "location": ("dimension", "string"), "row_id": ("dimension", "string"), "quantity": ("measure", "number"),
    }
    return SemanticCatalog(provider="cube", instance="local", objects=[
        SemanticObject(ref=f"{MODEL}/{name}", kind=kind, data_type=dtype, title=name)
        for name, (kind, dtype) in members.items()
    ])


class RecordingProvider:
    def __init__(self, catalog, *, complete=True, wrong_pair=False, duplicate=False, empty_group=None):
        self.catalog = catalog
        self.complete = complete
        self.wrong_pair = wrong_pair
        self.duplicate = duplicate
        self.empty_group = empty_group
        self.requests = []

    def capabilities(self):
        return ProviderCapabilities(aggregate_queries=True, entity_grain_queries=False, time_dimensions=True,
                                    compiled_sql=False, hierarchies=False, max_rows_per_query=1000)

    async def validate_dataset(self, spec, credentials):
        pass

    async def execute(self, spec, credentials, *, with_sql):
        self.requests.append(spec)
        values = {f.member: f.values[0] for f in spec.filters}
        if self.wrong_pair:
            values[f"{MODEL}/location"] = "different"
        refs = [*spec.measures, *spec.dimensions]
        row = [values.get(ref, {f"{MODEL}/quantity": 5,
                               f"{MODEL}/row_id": values.get(f"{MODEL}/group", "") + values.get(f"{MODEL}/location", ""),
                               f"{MODEL}/observed": "2026-01-05T00:00:00"}.get(ref)) for ref in refs]
        rows = [] if self.empty_group is not None and values.get(f"{MODEL}/group") == self.empty_group else [row, row] if self.duplicate else [row]
        return Dataset(spec=spec, columns=[
            Column(ref=ref, role="measure" if ref in spec.measures else "dimension", data_type=self.catalog.get(ref).data_type)
            for ref in refs
        ], rows=rows, provenance=[
            QueryProvenance(provider="cube", instance="local", native_query={}, rows=len(rows), elapsed_ms=0,
                            retrieval_complete=self.complete)
        ])


def context(catalog, **options):
    return ExecutionContext(RecordingProvider(catalog, **options), None, catalog,
                            Scope(("2026-01-05", "2026-01-11"), f"{MODEL}/processed"))


def bundle(header, source):
    guide = "---\n" + yaml.safe_dump({"name": "demo.rows", "version": "1.0.0", "description": "Review rows.", **header},
                                       sort_keys=False) + "---\n\nReview the observations."
    registration = register_source(source, guide)
    return PlainPythonMethod(source, guide, registration)


def pair_method():
    return bundle({
        "data_inputs": {"lines": {"date_role": "date", "period_parameter": "window", "whole_period": "week",
                                  "columns": {key: {"kind": kind} for key, kind in [
                                      ("group", "dimension"), ("location", "dimension"),
                                      ("row_id", "dimension"), ("quantity", "measure"),
                                  ]}}},
        "pair_input": {"parameter": "targets", "table": "lines", "keys": ["group", "location"],
                       "line_role": "row_id", "measure_role": "quantity", "date_lookup_role": "lookup",
                       "omit_missing_second": True},
        "result_inputs": {"targets": {"required": True, "type": "table", "result_port": "drivers"}},
    }, "def analyze(lines, targets):\n    return lines\n")


@pytest.mark.asyncio
async def test_table_date_is_a_binding_not_the_run_date_or_an_output_bucket(catalog):
    method = bundle({"data_inputs": {
        "snap": {"period_parameter": "day", "date_role": "snapshot_date", "columns": {"quantity": {"kind": "measure"}}},
        "current": {"period_parameter": "window", "date_role": "recorded_date", "columns": {"quantity": {"kind": "measure"}}},
    }}, "def analyze(snap, current):\n    return current\n")
    ctx = context(catalog)
    bindings = {"quantity": f"{MODEL}/quantity", "snapshot_date": f"{MODEL}/observed", "recorded_date": f"{MODEL}/processed"}
    check_query_inputs(method.manifest, bindings, catalog)
    _, evidence = await query_inputs(ctx, method.manifest.data_inputs, method.manifest.roles, bindings,
                                     {"day": ("2026-01-05", "2026-01-05"), "window": ctx.scope.date_range})
    assert [spec.time.dimension for spec in ctx.provider.requests] == [f"{MODEL}/observed", f"{MODEL}/processed"]
    assert all(spec.time.granularity is None for spec in ctx.provider.requests)
    assert evidence["snap"]["period"] == ("2026-01-05", "2026-01-05")
    assert evidence["snap"]["columns"] == ["quantity"]
    for invalid in ({**bindings, "snapshot_date": f"{MODEL}/quantity"}, {**bindings, "snapshot_date": "cube://local/hidden/date"}):
        with pytest.raises(InvalidBinding, match="field"):
            check_query_inputs(method.manifest, invalid, catalog)


def test_absent_fields_and_step_prose_round_trip():
    assert "date_role" not in DataInput(columns={"value": RoleSpec(kind="measure")}).model_dump()
    legacy = MethodManifest(name="demo.old", version="1.0.0", kind="query", description="Old",
                            execution="dataframe", roles={}, outputs=[])
    assert "pair_input" not in legacy.model_dump()
    assert "field_refs" not in PlanStep(method="demo.old").model_dump()
    typed = PlanStep(method="demo.old", purpose="a" * 3_000 + "\n[[step:earlier]]", field_refs=[f"{MODEL}/quantity"])
    assert PlanStep.model_validate_json(typed.model_dump_json()) == typed
    with pytest.raises(ValueError, match="3,000"):
        PlanStep(method="demo.old", purpose="a" * 3_001)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_error", [None, "incomplete", "wrong_pair", "duplicate"])
async def test_pairs_use_bound_lookup_and_the_original_paired_values(catalog, provider_error):
    method = pair_method()
    assert method.registration.pairs == method.manifest.pair_input
    ctx = context(catalog, complete=provider_error != "incomplete",
                  wrong_pair=provider_error == "wrong_pair", duplicate=provider_error == "duplicate")
    bind = {name: f"{MODEL}/{name}" for name in ("group", "location", "row_id", "quantity", "lookup")}
    bind["date"] = f"{MODEL}/observed"
    params = {"targets": [{"group": "A", "location": "U", "contribution": 4},
                          {"group": "B", "location": "V"}, {"group": "C", "location": None}],
              "window": ctx.scope.date_range}
    if provider_error:
        with pytest.raises(Refused):
            await query_bound_pairs(ctx, method.manifest, bind, params)
        return
    rows, evidence, passed = await query_bound_pairs(ctx, method.manifest, bind, params)
    assert [(row["group"], row["location"]) for row in rows["lines"]] == [("A", "U"), ("B", "V")]
    assert evidence["lines"]["omitted_pairs"] == 1 and evidence["lines"]["retrieval_complete"]
    assert passed["targets"] == [{"group": "A", "location": "U"}, {"group": "B", "location": "V"}]
    for spec in ctx.provider.requests:
        assert spec.time.dimension == f"{MODEL}/observed"
        assert spec.filters[0].member == bind["lookup"]
        assert spec.filters[0].values == [f"202601{day:02d}" for day in range(5, 12)]
    catalog.objects.append(SemanticObject(ref="cube://local/other/lookup", kind="dimension", data_type="string", title="Other lookup"))
    with pytest.raises(InvalidBinding, match="single model"):
        check_query_inputs(method.manifest, {**bind, "lookup": "cube://local/other/lookup"}, catalog)


@pytest.mark.asyncio
async def test_one_week_and_complete_empty_pairs_keep_the_keys_and_schema(catalog):
    method = pair_method()
    ctx = context(catalog, empty_group="A")
    ctx.scope.date_range = ("2026-01-05", "2026-01-18")
    bind = {name: f"{MODEL}/{name}" for name in ("group", "location", "row_id", "quantity", "lookup")}
    bind["date"] = f"{MODEL}/observed"
    pairs = [{"group": "A", "location": "U"}, {"group": "B", "location": "V"}]
    with pytest.raises(Refused, match="one full week"):
        await query_bound_pairs(ctx, method.manifest, bind, {"targets": pairs, "window": ctx.scope.date_range})
    assert ctx.provider.requests == []
    window = ("2026-01-05", "2026-01-11")
    rows, evidence, passed = await query_bound_pairs(ctx, method.manifest, bind, {"targets": pairs, "window": window})
    assert [row["group"] for row in rows["lines"]] == ["B"]
    assert passed["targets"] == pairs and evidence["lines"]["retrieval_complete"] is True
    rows, evidence, passed = await query_bound_pairs(ctx, method.manifest, bind, {"targets": pairs[:1], "window": window})
    assert rows["lines"] == [] and passed["targets"] == pairs[:1]
    assert set(evidence["lines"]["columns"]) == {"date", "group", "location", "row_id", "quantity"}


@pytest.mark.asyncio
async def test_registry_requires_verified_pair_input_and_records_its_source_refs(catalog, isolated_plain):
    registry = MethodRegistry()
    method = registry.register(pair_method())
    upstream_refs = [f"cube://local/upstream/{key}" for key in ("group", "location")]
    catalog.objects.extend(SemanticObject(ref=ref, kind="dimension", data_type="string", title=ref.rsplit("/", 1)[-1])
                           for ref in upstream_refs)
    ctx = context(catalog)
    bindings = {name: f"{MODEL}/{name}" for name in ("group", "location", "row_id", "quantity", "lookup")}
    bindings["date"] = f"{MODEL}/observed"
    params = {"targets": [{"group": "A", "location": "U"}], "window": ctx.scope.date_range}

    for refs in (None, {"unrelated": upstream_refs}, {"targets": []}):
        with pytest.raises(InvalidBinding, match="no verified producer") as error:
            await registry.run(method.manifest.name, ctx, bindings, params, verified_result_refs=refs)
        assert error.value.details["field"] == "params.targets"
    assert ctx.provider.requests == []

    result = await registry.run(method.manifest.name, ctx, bindings, params,
                                verified_result_refs={"targets": upstream_refs})
    assert result.status == "success", (result.warnings, result.validation)
    assert len(ctx.provider.requests) == 1
    assert all(result.provenance.semantic_refs.count(ref) == 1 for ref in upstream_refs)


def test_pair_inputs_reject_cross_invocation_and_accept_an_open_recorded_table(catalog):
    method = pair_method()
    producer = SimpleNamespace(
        result_ports={"drivers": SimpleNamespace(type="table", path="primary.data")},
        result_outputs={"drivers": SimpleNamespace(keys={"group": "Group label", "location": "Location label"})},
    )
    registry = SimpleNamespace(get=lambda *_: SimpleNamespace(manifest=producer,
        registration=SimpleNamespace(layout=SimpleNamespace(keys={"group": "group", "location": "location"}))))
    rows = [{"group": "A", "location": None, "contribution": 42}]
    source = SimpleNamespace(
        invocation_id="invocation", step=SimpleNamespace(id="source", method="producer", method_version="1.0.0",
            bindings={key: f"{MODEL}/{key}" for key in ("group", "location")}),
        result=SimpleNamespace(status="success", primary=SimpleNamespace(type="table", data=rows,
            columns=[SimpleNamespace(name=key, ref=f"{MODEL}/{key}", role="dimension") for key in ("group", "location")])),
    )
    link = SimpleNamespace(kind="port", target_input="targets", from_step_id="source", to_step_id="target")
    run = SimpleNamespace(steps=[source], recipe_invocation=SimpleNamespace(id="invocation", step_id_map={}),
                          recipe_snapshot=SimpleNamespace(compiled_plan=SimpleNamespace(handoffs=[link])))
    step = PlanStep(id="target", method=method.manifest.name, params={"targets": rows})
    evidence = [{"field": "params.targets", "source": {"source": "step", "step_id": "source", "output": "primary.data"}}]
    assert check_recorded_result_inputs(run, step, method, registry, catalog, evidence) == {
        "targets": [f"{MODEL}/group", f"{MODEL}/location"],
    }
    target_spec = method.manifest.parameters["targets"]
    method.manifest.parameters["targets"] = target_spec.model_copy(update={"recorded_result": True})
    published_columns = producer.result_outputs
    producer.result_outputs = {}
    with pytest.raises(InvalidBinding, match="pair key columns"):
        check_recorded_result_inputs(run, step, method, registry, catalog, evidence)
    producer.result_outputs = published_columns
    source.invocation_id = "other-invocation"
    with pytest.raises(InvalidBinding, match="this invocation"):
        check_recorded_result_inputs(run, step, method, registry, catalog, evidence)


def test_operator_history_retains_inactive_exact_versions(monkeypatch):
    def skill(name, version):
        return SkillMethod(f"---\nname: {name}\nversion: {version}\ndescription: Review observations.\n---\n\nReview.")
    old = skill("demo.compare", "1.0.0")
    active = skill("demo.compare", "2.0.0")
    active.previous_versions = [old]
    name = "fixture_approved_operator"
    monkeypatch.setitem(sys.modules, name, SimpleNamespace(METHODS=[active]))
    settings = SimpleNamespace(method_modules=(name,), skills_dir=None, project_dir=None)
    registry = configured_registry(settings)
    assert registry.get("demo.compare") is active
    assert registry.get("demo.compare", "1.0.0") is old
    active.previous_versions = [deepcopy(old), old]
    with pytest.raises(ValueError, match="Invalid previous version"):
        configured_registry(settings)
