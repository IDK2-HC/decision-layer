"""The same Method input contracts apply at publication and execution."""

import pytest

from decision_layer.core.errors import UnknownSemanticObject
from decision_layer.core.models import (
    Artifact, ArtifactColumn, CallerInfo, DataInput, MethodManifest, ParamSpec, PlanStep, ResultInputContract,
    Recipe, ResultOutput, ResultPort, RoleSpec, Run,
)
from decision_layer.methods import ExecutionContext, InvalidBinding, Scope, registry
from decision_layer.methods.base import Method
from decision_layer.methods.input_contracts import check_query_inputs, check_result_table
from decision_layer.methods.output import Table
from decision_layer.recipes.compiler import compile_recipe
from decision_layer.recipes.loader import RecipeStore
from decision_layer.recipes.input_contracts import check_recorded_result_inputs
from decision_layer.runs.engine import RunEngine
from decision_layer.runs.store import MemoryRunStore
from tests.support.semantic import AMOUNT, AOV, CAT, CREDS, DT, Q3, FakeProvider


SHIPMENT = {"version": 1, "source": "catalog", "concept": "shipment_weight", "unit": "kg",
            "reason": "Compare kilograms shipped to customers."}
TABLE = {"version": 1, "source": "result", "grain": "aggregate", "keys": ["product"],
         "columns": {"product": {"concept": "product_group"},
                     "weight": {"concept": "shipment_weight", "unit": "kg"}},
         "reason": "One shipment total per product group."}


class ShipmentTable(Method):
    def __init__(self, rows, ref=AMOUNT):
        self.rows, self.result_ref = rows, ref
        self.manifest = MethodManifest(
            name="test.shipment_table", version="1.0.0", description="Shipments", kind="query",
            execution="semantic_pushdown", outputs=["table"],
            roles={"product": RoleSpec(kind="dimension"), "weight": RoleSpec(kind="measure", input_contract=SHIPMENT)},
            result_ports={"shipments": ResultPort(path="primary.data", label="Shipments by product", type="table")},
            result_outputs={"shipments": ResultOutput(label="Shipments", keys={"product": "product", "weight": "weight"})},
        )

    async def run(self, ctx, bindings, params):
        return Table(self.rows, columns=[
            ArtifactColumn(name="product", ref=bindings["product"], role="dimension"),
            ArtifactColumn(name="weight", ref=self.result_ref, role="measure"),
        ])


class ConsumeShipments(Method):
    manifest = MethodManifest(
        name="test.consume_shipments", version="1.0.0", description="Read shipments only", kind="query",
        execution="semantic_pushdown", outputs=["table"], roles={},
        parameters={"shipments": ParamSpec(type="table", required=True, result_port="shipments", input_contract=TABLE)},
    )

    def __init__(self):
        self.calls = 0

    async def run(self, ctx, bindings, params):
        self.calls += 1
        return Table(params["shipments"])


@pytest.fixture
def fixture(tmp_path, cube_meta):
    provider = FakeProvider(cube_meta)
    provider.catalog.get(AMOUNT).metadata = {"concept": "shipment_weight", "unit": "kg"}
    provider.catalog.get(AOV).metadata = {"concept": "inventory_weight", "unit": "kg"}
    provider.catalog.get(CAT).metadata = {"concept": "product_group"}
    own = registry.copy()
    producer = ShipmentTable([{"product": "A", "weight": 7000}])
    consumer = ConsumeShipments()
    own.register(producer)
    own.register(consumer)
    draft = Recipe(name="test-contracts", version="1.0.0", title="Shipment table", description="Review shipments",
                   mode="pipeline", authoring="natural", status="draft", semantic_scope={"primary_metric": AMOUNT},
                   steps=[PlanStep(id="ship", method=producer.manifest.name, purpose="Read shipment weights by product.",
                                   bindings={"product": CAT, "weight": AMOUNT}),
                          PlanStep(id="read", method=consumer.manifest.name, purpose="Review the shipment totals.")])
    store = RecipeStore(tmp_path, "cube", "local", registry=own)
    return provider, own, producer, consumer, draft, store



@pytest.mark.parametrize("policy", [
    {"allowed": ["literal"], "default": "literal"},
    {"allowed": ["step"], "default": "previous_result"},
])
def test_contracted_table_cannot_declare_a_second_source_policy(policy):
    with pytest.raises(ValueError, match="Omit source_policy"):
        ParamSpec.model_validate({
            "type": "table", "required": True, "result_port": "shipments",
            "input_contract": TABLE, "source_policy": policy,
        })

def test_old_manifest_serializes_without_empty_contracts_and_new_contract_round_trips(fixture):
    _, _, producer, consumer, _, _ = fixture
    serialized = producer.manifest.model_dump(mode="json")
    assert "input_contract" not in serialized["roles"]["product"]
    assert serialized["roles"]["weight"]["input_contract"]["concept"] == "shipment_weight"
    assert "input_contract" not in DataInput(measures=["value"]).model_dump(mode="json")
    assert "input_contract" not in ParamSpec(type="table").model_dump(mode="json")
    assert MethodManifest.model_validate_json(consumer.manifest.model_dump_json()) == consumer.manifest
    with pytest.raises(ValueError, match="fixed_reason"):
        RoleSpec(kind="measure", input_contract={**SHIPMENT, "allowed_refs": [AMOUNT]})


@pytest.mark.parametrize("mode", ["wrong_concept", "unit_missing", "hidden", "wrong_pin"])
async def test_compile_and_runtime_check_the_callers_verified_field(fixture, mode):
    provider, own, producer, _, draft, _ = fixture
    ref = AOV if mode in {"wrong_concept", "wrong_pin"} else AMOUNT
    if mode == "hidden":
        provider.catalog.get(ref).public = False
    elif mode == "unit_missing":
        provider.catalog.get(ref).metadata.pop("unit")
    elif mode == "wrong_pin":
        provider.catalog.get(ref).metadata = provider.catalog.get(AMOUNT).metadata.copy()
        producer.manifest.roles["weight"] = RoleSpec(
            kind="measure", input_contract={**SHIPMENT, "allowed_refs": [AMOUNT], "fixed_reason": "Required formula"})
    draft.steps[0].bindings["weight"] = ref
    checked = await compile_recipe(draft, own, provider, CREDS)
    assert checked["status"] == "blocked", checked
    ctx = ExecutionContext(provider, CREDS, provider.catalog, Scope())
    with pytest.raises((InvalidBinding, UnknownSemanticObject)):
        await own.run(producer.manifest.name, ctx, draft.steps[0].bindings, {})
    assert provider.calls == 0


def test_catalog_query_declares_the_actual_grain_keys(fixture):
    provider, _, producer, _, draft, _ = fixture
    contract = {"version": 1, "source": "catalog", "grain": "aggregate", "keys": ["product"], "reason": "Per product"}
    producer.manifest.data_inputs["data"] = DataInput(measures=["weight"], dimensions=["product"], input_contract=contract)
    check_query_inputs(producer.manifest, draft.steps[0].bindings, provider.catalog)
    with pytest.raises(InvalidBinding, match="grain"):
        check_query_inputs(producer.manifest, {"weight": AMOUNT}, provider.catalog)


@pytest.mark.parametrize("explicit, recorded", [(False, False), (True, False), (True, True)])
async def test_compile_publish_and_run_the_declared_table_from_the_same_invocation(fixture, explicit, recorded):
    provider, own, producer, consumer, draft, store = fixture
    if recorded:
        producer.rows = []
        producer.manifest.result_outputs = {}
        consumer.manifest = consumer.manifest.model_copy(update={
            "parameters": {"shipments": ParamSpec(type="table", required=True, result_port="shipments", recorded_result=True)}
        })
        assert "recorded_result" not in ParamSpec(type="table").model_dump(mode="json")
        with pytest.raises(InvalidBinding, match="verified producer"):
            await own.run(consumer.manifest.name, ExecutionContext(provider, CREDS, provider.catalog, Scope()),
                          {}, {"shipments": []})
    if explicit:
        draft.steps[1].params["shipments"] = "$steps.ship.primary.data"
    compiled = await compile_recipe(draft, own, provider, CREDS)
    assert compiled["status"] == "valid", compiled
    saved = Recipe.model_validate(compiled["recipe"])
    assert [(edge.from_step_id, edge.to_step_id, edge.target_input) for edge in saved.compiled_plan.handoffs] == [
        ("ship", "read", "shipments")
    ]
    store.save(saved, None)
    store.publish(saved.name, saved.version)
    engine = RunEngine(provider, store, MemoryRunStore(), registry=own)
    try:
        run = await engine.start(CREDS, CallerInfo(subject="analyst"), recipe=saved.name, question="Review",
                                 scope={"date_range": Q3})
        assert run.status == "completed"
        assert consumer.calls == 1
        assert run.steps[1].result.primary.data == producer.rows
        assert run.steps[1].result.provenance.semantic_refs == ([CAT, AMOUNT] if not recorded else run.steps[0].result.provenance.semantic_refs)
        assert run.steps[1].input_resolutions[0]["source"]["step_id"] == run.steps[0].step.id
        assert Run.model_validate_json(run.model_dump_json()) == run
        assert provider.calls == 0
        plan = run.recipe_snapshot.compiled_plan
        original_links = plan.handoffs
        plan.handoffs = []
        with pytest.raises(InvalidBinding, match="this invocation"):
            check_recorded_result_inputs(run, run.steps[1].step, consumer, own, provider.catalog,
                                         run.steps[1].input_resolutions)
        plan.handoffs = original_links
        run.steps[0].invocation_id = "different-invocation"
        with pytest.raises(InvalidBinding, match="this invocation"):
            check_recorded_result_inputs(run, run.steps[1].step, consumer, own, provider.catalog,
                                         run.steps[1].input_resolutions)
    finally:
        engine.jobs.shutdown()


@pytest.mark.parametrize("bad_rows,other_ref", [
    ([{"product": "A", "weight": None}], False),
    ([{"product": "A", "weight": 1}, {"product": "A", "weight": 2}], False),
    ([{"product": "A", "weight": 1}], True),
])
async def test_runtime_blocks_wrong_field_or_incomplete_or_duplicate_rows(fixture, bad_rows, other_ref):
    provider, own, producer, consumer, draft, store = fixture
    producer.rows = bad_rows
    if other_ref:
        producer.result_ref = AOV
    compiled = await compile_recipe(draft, own, provider, CREDS)
    assert compiled["status"] == "valid", compiled
    saved = Recipe.model_validate(compiled["recipe"])
    store.save(saved, None)
    store.publish(saved.name, saved.version)
    engine = RunEngine(provider, store, MemoryRunStore(), registry=own)
    try:
        run = await engine.start(CREDS, CallerInfo(subject="analyst"), recipe=saved.name, question="Review",
                                 scope={"date_range": Q3})
        assert run.status != "completed" or run.steps[-1].result.status != "success"
        assert consumer.calls == provider.calls == 0
    finally:
        engine.jobs.shutdown()


def test_result_time_must_match_declared_buckets_and_have_unique_keys(fixture):
    provider, _, _, _, _, _ = fixture
    provider.catalog.get(DT).metadata["concept"] = "shipment_date"
    contract = ResultInputContract.model_validate({
        **TABLE, "keys": ["date"], "time_granularity": "week",
        "columns": {"date": {"concept": "shipment_date"}, "weight": TABLE["columns"]["weight"]},
    })
    artifact = Artifact(type="table", columns=[
        ArtifactColumn(name="date", ref=DT, role="time", granularity="week"),
        ArtifactColumn(name="weight", ref=AMOUNT, role="measure"),
    ], data=[{"date": "2026-11-23", "weight": 3}])
    check_result_table(contract, artifact, artifact.data, provider.catalog, field="shipments")
    for value in ("not-a-date", "2026-11-24", "2026-11-23T03:00:00"):
        with pytest.raises(InvalidBinding, match="missing or invalid"):
            check_result_table(contract, artifact, [{"date": value, "weight": 3}], provider.catalog, field="shipments")
    with pytest.raises(InvalidBinding, match="duplicate"):
        rows = [*artifact.data, {"date": "2026-11-23T00:00:00", "weight": 5}]
        check_result_table(contract, artifact, rows, provider.catalog, field="shipments")
    artifact.columns[0].granularity = "day"
    with pytest.raises(InvalidBinding, match="grain"):
        check_result_table(contract, artifact, artifact.data, provider.catalog, field="shipments")
