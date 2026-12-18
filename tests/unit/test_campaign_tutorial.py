import pytest
import yaml
import json
from httpx import Client, MockTransport, Response

from decision_layer.cli import project_registry
from decision_layer.core.models import (
    AgentSelectionChoice,
    CallerInfo,
    Column,
    Dataset,
    DatasetSpec,
    Filter,
    PlanStep,
    QueryProvenance,
    Recipe,
    SemanticCatalog,
    SemanticObject,
    TimeScope,
)
from decision_layer.methods.isolated_worker import one_job
from decision_layer.methods import plain
from decision_layer.demo import campaign_tutorial
from decision_layer.project_scaffold import init_project
from decision_layer.recipes.compiler import compile_recipe
from decision_layer.recipes.loader import RecipeStore
from decision_layer.runs.engine import RunEngine
from decision_layer.runs.skills import SkillFinishRequest, SkillQueryRequest
from decision_layer.runs.store import MemoryRunStore
from tests.support.semantic import CREDS, FakeProvider


async def test_tutorial_keeps_the_verified_campaign_through_both_handoffs(
    tmp_path, monkeypatch
):
    project = init_project(tmp_path, "tutorial", empty=True)
    campaign_tutorial.install(project)
    registry = project_registry(project)
    prefix = "cube://journey/campaign_household_outcomes/"
    date, entity = prefix + "campaign_start_date", prefix + "observation_id"
    objects = [
        SemanticObject(
            ref=prefix + name,
            title=name.replace("_", " "),
            kind=kind,
            data_type=datatype,
            entity=entity,
            time_dimension=date,
        )
        for name, kind, datatype in (
            ("campaign_id", "dimension", "string"),
            ("campaign_start_date", "time_dimension", "time"),
            ("observation_id", "dimension", "string"),
            ("targeted", "dimension", "number"),
            ("count", "measure", "number"),
            ("pre_sales_mean", "measure", "number"),
            ("pre_frequency_mean", "measure", "number"),
            ("post_sales_mean", "measure", "number"),
        )
    ]

    class Provider(FakeProvider):
        instance = "journey"

        def __init__(self):
            self.catalog = SemanticCatalog(
                provider="cube", instance=self.instance, objects=objects
            )

        async def execute(self, spec, _credentials, *, with_sql=False):
            rows = []
            for campaign, size in (("8", 40), ("15", 32)):
                if spec.filters and campaign != "8":
                    continue
                for listed in (0, 1):
                    for index in range(size):
                        pre_sales = 5 + index
                        frequency = 1 + index % 7
                        rows.append(
                            {
                                prefix + "campaign_id": campaign,
                                entity: f"{campaign}:{listed}:{index}",
                                prefix + "targeted": listed,
                                prefix + "pre_sales_mean": pre_sales,
                                prefix + "pre_frequency_mean": frequency,
                                prefix + "post_sales_mean": 3 * listed
                                + 2 * pre_sales
                                + frequency,
                            }
                        )
            keys = ([spec.entity] if spec.entity else []) + spec.dimensions
            groups = {}
            for row in rows:
                groups.setdefault(tuple(row[key] for key in keys), []).append(row)
            columns = [
                Column(
                    ref=field,
                    role="entity" if field == spec.entity else "dimension",
                    data_type=self.catalog.get(field).data_type,
                )
                for field in keys
            ] + [
                Column(ref=field, role="measure", data_type="number")
                for field in spec.measures
            ]
            observations = [
                [
                    *key,
                    *(
                        len(group)
                        if field == prefix + "count"
                        else sum(row[field] for row in group) / len(group)
                        for field in spec.measures
                    ),
                ]
                for key, group in groups.items()
            ]
            provenance = QueryProvenance(
                provider="cube",
                instance=self.instance,
                native_query={},
                rows=len(observations),
                elapsed_ms=0,
                retrieval_complete=True,
            )
            return Dataset(
                spec=spec, columns=columns, rows=observations, provenance=[provenance]
            )

    async def fixture_worker(source, tables, options, *, timeout):
        return one_job(
            {
                "source": source,
                "mode": "run",
                "tables": tables,
                "options": options,
                "timeout": timeout,
            }
        )

    async def fixture_ready():
        pass

    provider = Provider()
    monkeypatch.setattr(plain, "ensure_isolation_ready", fixture_ready)
    monkeypatch.setattr(plain, "execute_isolated", fixture_worker)
    source = campaign_tutorial._ASSETS.joinpath("recipe.yaml").read_text(
        encoding="utf-8"
    )
    compiled = await compile_recipe(
        Recipe.model_validate(yaml.safe_load(source)), registry, provider, CREDS
    )
    assert compiled["status"] == "valid", [
        (
            d["step_id"],
            d["code"],
            d["message"],
            [c["ref"] for c in d.get("candidates", [])],
        )
        for d in compiled["diagnostics"]
    ]
    assert [
        (edge["from_step_id"], edge["to_step_id"], edge["member"], edge["kind"])
        for edge in compiled["plan"]["handoffs"]
    ] == [
        ("campaigns", "groups", prefix + "campaign_id", "ranked"),
        ("groups", "adjustment", prefix + "campaign_id", "port"),
    ]
    binding = compiled["recipe"]["steps"][2]["bindings"]
    assert binding["observation_id"] == entity
    recipe = Recipe.model_validate(compiled["recipe"])
    recipes = RecipeStore(tmp_path / "recipes", "cube", "journey", registry=registry)
    recipes.activate(recipe, None, actor="test")
    engine = RunEngine(provider, recipes, MemoryRunStore(), registry=registry)
    caller = CallerInfo(subject="test")
    dates = ["2001-01-01", "2001-06-30"]
    reason = "Campaign 8 has the larger smaller-group sample."
    campaign, targeted = prefix + "campaign_id", prefix + "targeted"
    try:
        run = await engine.start(
            CREDS,
            caller,
            recipe=recipe.name,
            question="Review the campaign",
            scope={"date_range": dates, "time_dimension": date},
        )
        assert run.awaiting_wiring, (
            run.error,
            [
                (
                    step.step.id,
                    step.result.status,
                    step.result.warnings,
                    step.result.validation,
                )
                for step in run.steps
            ],
        )
        key, selection = next(iter(run.awaiting_wiring["selections"].items()))
        assert selection["candidates"][0]["path"] == [
            {"member": campaign, "value": "8"}
        ]
        run, _ = await engine.step(
            CREDS,
            caller,
            run.id,
            PlanStep(id="groups", method="journey.check_campaign_groups"),
            selection_choices={key: AgentSelectionChoice(ranks=[1], reason=reason)},
        )
        condition = Filter(member=campaign, operator="equals", values=["8"])
        _, recorded = await engine.skill_query(
            CREDS,
            caller,
            run.id,
            "groups",
            SkillQueryRequest(
                id="cohorts",
                purpose="Review the selected groups",
                spec=DatasetSpec(
                    grain="aggregate",
                    measures=[
                        prefix + name
                        for name in (
                            "count",
                            "pre_sales_mean",
                            "pre_frequency_mean",
                            "post_sales_mean",
                        )
                    ],
                    dimensions=[campaign, targeted],
                    filters=[condition],
                    time=TimeScope(dimension=date, date_range=dates),
                    limit_rows=100,
                ),
            ),
        )
        assert recorded.status == "success", recorded.error
        await engine.finish_skill(
            CREDS,
            caller,
            run.id,
            "groups",
            SkillFinishRequest(
                reason="The recorded query verifies both groups.",
                outputs={
                    "confirmed_campaign": {
                        "fields": {"campaign_id": campaign},
                        "rows": [{"campaign_id": "8"}],
                    },
                },
            ),
        )
        finished = await engine.get(CREDS, caller, run.id)
        assert [step.result.status for step in finished.steps] == ["success"] * 3
        estimate = finished.steps[-1].result.primary.data
        assert estimate["value"] == pytest.approx(3.0)
        assert estimate["n_observations"] == 80
        assert estimate["causal_claim"] == "not_established"
        assert finished.query_attempts[-1].spec.filters == [condition]
        assert any(
            item.get("selection", {}).get("reason") == reason
            for item in finished.steps[-1].input_resolutions
        )
    finally:
        engine.jobs.shutdown()


def test_seed_only_saves_once_and_preserves_user_files(tmp_path):
    project = init_project(tmp_path, "tutorial", empty=True)
    campaign_tutorial.install(project)
    source = project.methods_dir / "campaign_rank" / "method.py"
    source.write_text("edited file\n", encoding="utf-8")
    campaign_tutorial.install(project)
    assert source.read_text(encoding="utf-8") == "edited file\n"
    requests = []

    def handle(request):
        requests.append((request.method, request.url.path))
        return Response(404 if request.method == "GET" else 200, json={})

    with Client(
        transport=MockTransport(handle), base_url="http://127.0.0.1:8000/api"
    ) as client:
        campaign_tutorial.seed_recipe(client, project)
        campaign_tutorial.seed_recipe(client, project)
    assert requests == [
        ("GET", f"/api/recipes/{campaign_tutorial.NAME}"),
        ("PUT", f"/api/recipes/{campaign_tutorial.NAME}"),
    ]


@pytest.mark.parametrize("base_version", ["1.0.0", "1.0.1"])
def test_localization_preserves_versions_and_user_edits(tmp_path, monkeypatch, base_version):
    project = init_project(tmp_path, "tutorial")
    campaign_tutorial.install(project)
    for name in campaign_tutorial._TUTORIAL_METHODS:
        folder = project.methods_dir / name
        guide = folder / "SKILL.md"
        guide.write_text(guide.read_text().replace("version: 1.0.2", f"version: {base_version}"))
        compiled = folder / "compiled-method.json"
        if compiled.is_file():
            doc = json.loads(compiled.read_text())
            doc["manifest"]["version"] = base_version
            compiled.write_text(json.dumps(doc))
    originals = {
        name: campaign_tutorial._file_hashes(project.methods_dir / name)
        for name in (*campaign_tutorial._STARTERS, *campaign_tutorial._TUTORIAL_METHODS)
    }
    checksums = {name: plain.digest(json.dumps(files, sort_keys=True)) for name, files in originals.items()}
    monkeypatch.setattr(campaign_tutorial, "_STOCK_METHODS", checksums)
    monkeypatch.setattr(campaign_tutorial, "_REHEARSAL_METHODS", checksums)
    edited = project.methods_dir / "matching" / "SKILL.md"
    edited.write_text(edited.read_text() + "\nKeep this local guidance.\n")
    old_recipe = project.root / "recipes" / f"{campaign_tutorial.NAME}@{base_version}.yaml"
    old_recipe.write_text("prior recipe bytes")
    monkeypatch.setitem(campaign_tutorial._STOCK_RECIPES, base_version, plain.digest("prior recipe bytes"))

    campaign_tutorial.localize_stock_methods(project)
    campaign_tutorial.localize_stock_methods(project)
    assert "Keep this local guidance." in edited.read_text()
    assert old_recipe.read_text() == "prior recipe bytes"
    registry = project_registry(project)
    assert registry.get("journey.rank_campaigns").manifest.version == "1.0.2"
    assert registry.get("journey.rank_campaigns", base_version).manifest.version == base_version
    assert registry.get("stats.regression_adjustment").manifest.version == "2.2.1"
    assert registry.get("stats.regression_adjustment", "2.2.0").manifest.version == "2.2.0"

    published = []

    def handle(request):
        if request.method == "GET":
            return Response(200, json={"version": base_version})
        published.append(json.loads(request.content))
        return Response(200, json={})

    with Client(
        transport=MockTransport(handle), base_url="http://127.0.0.1:8000/api"
    ) as client:
        campaign_tutorial.seed_recipe(client, project)
        campaign_tutorial.seed_recipe(client, project)
    assert len(published) == 1
    assert published[0]["base_version"] == base_version
    assert published[0]["recipe"]["version"] == "1.0.2"
