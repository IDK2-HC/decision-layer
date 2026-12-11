from pathlib import Path

import pytest

from decision_layer.methods.assets import CreateRequest, DraftRequest, MethodAssets, RevisionRequest
from decision_layer.methods.registry import MethodRegistry
from decision_layer.methods.templates import plain_guide


async def test_plain_draft_checks_in_worker_and_never_imports_on_publish_or_restore(tmp_path, monkeypatch):
    from decision_layer.methods import isolation

    calls = []
    marker = tmp_path / "control-plane-import"
    source = (f'open({str(marker)!r}, "w").close()\n'
              'def analyze(data, descending=True):\n    return data.sort_values("value", ascending=not descending)\n')

    async def check(content, tables, options, *, check, timeout):
        calls.append((content, tables, options, check))
        return {"parameters": [{"name": "data", "required": True},
                                {"name": "descending", "required": False, "default": True}]}

    monkeypatch.setattr(isolation, "execute_isolated", check)
    store = MethodAssets(tmp_path, MethodRegistry())
    draft = store.create(CreateRequest(
        implementation="python", authoring="plain", name="workshop.safe_rank",
        label="Ranking", description="Rank the values in one table.", content=source,
        skill_markdown=plain_guide("workshop.safe_rank", "Ranking", "Rank the values."),
    ), "author")
    result = await store.check(draft["name"], draft["revision"])
    assert result["validation"]["status"] == "pass"
    store.publish(draft["name"], RevisionRequest(revision=draft["revision"], reviewed=True), "publisher")
    restored = MethodAssets(tmp_path, MethodRegistry())
    method = restored.registry.get(draft["name"], "0.1.0")
    assert method.plain_authoring and method.source_snapshot.files[0].content == source
    assert method.input_origin == "plain_defaults"
    assert method.manifest.data_inputs["data"].columns == method.manifest.roles
    assert method.manifest.roles["value"].default_binding == "primary_metric"
    assert method.manifest.roles["group"].required is False
    assert method.manifest.parameters["descending"].default is True
    assert calls == [(source, {}, {}, True)] and not marker.exists()
    assert not list((tmp_path / "dl_method_assets").glob("a_*.py"))


@pytest.mark.parametrize("origin", ["plain_defaults", "author_input_mapping"])
def test_plain_input_origin_is_exposed_without_changing_the_registered_contract(tmp_path, provider, origin):
    from fastapi.testclient import TestClient

    from decision_layer.api.app import create_app
    from decision_layer.core.models import DataInput, RoleSpec
    from decision_layer.methods.plain import PlainPythonMethod, register_source
    from decision_layer.settings import Settings

    app = create_app(Settings(database_url="memory", recipes_dir=str(tmp_path / "recipes"),
                              method_assets_dir=str(tmp_path / "methods"), allow_service_credentials=True,
                              cube_api_secret="a-test-key-that-is-at-least-32-characters", cube_service_groups=("ecommerce",)), provider)
    name = "workshop.origin"
    source = "def analyze(data):\n    return data"
    guide = plain_guide(name, "Read aggregates", "Read the selected metric.")
    declaration = ({"data": DataInput(columns={"amount": RoleSpec(kind="measure")})}
                   if origin == "author_input_mapping" else None)
    registration = register_source(source, guide, data_inputs=declaration)
    method = PlainPythonMethod(source, guide, registration)
    app.state.method_assets.registry.register(method)
    with TestClient(app) as client:
        detail = client.get(f"/methods/{name}?version=0.1.0").json()
        summary = next(item for item in client.get("/methods").json() if item["name"] == name)
        tools = client.get(f"/tools/{name}").json()
        source_info = client.get(f"/methods/{name}/source").json()
    assert {item["input_origin"] for item in (detail, summary, tools, source_info)} == {origin}
    assert detail["data_inputs"] == method.manifest.model_dump(mode="json")["data_inputs"]
    assert "input_origin" not in method.manifest.model_dump()


async def test_plain_defaults_compile_and_run_with_a_recipe_primary_metric(tmp_path, cube_meta, isolated_plain):
    from decision_layer.core.models import CallerInfo, PlanStep, Recipe, SemanticScope
    from decision_layer.methods.plain import PlainPythonMethod, register_source
    from decision_layer.recipes.compiler import compile_recipe
    from decision_layer.recipes.loader import RecipeStore
    from decision_layer.recipes.wiring import short
    from decision_layer.runs.engine import RunEngine
    from decision_layer.runs.store import MemoryRunStore
    from tests.support.semantic import AMOUNT, CREDS, Q3
    from tests.unit.test_mixed_handoffs import CompleteQueryProvider

    provider, registry = CompleteQueryProvider(cube_meta), MethodRegistry()
    name = "workshop.aggregate"
    source = "def analyze(data):\n    return float(data.value.sum())\n"
    guide = plain_guide(name, "Sum values", "Sum the selected metric.")
    registry.register(PlainPythonMethod(source, guide, register_source(source, guide)))
    recipes = RecipeStore(tmp_path / "recipes", "cube", "local", registry=registry)
    engine = RunEngine(provider, recipes, MemoryRunStore(), registry=registry)
    draft = Recipe(name="aggregate", version="1.0.0", title="Aggregate", description="Read the metric",
                   authoring="natural", mode="pipeline", status="draft", semantic_scope=SemanticScope(primary_metric=AMOUNT),
                   steps=[PlanStep(id="total", method=name, purpose=f"Sum @{short(AMOUNT)}.")])
    try:
        compiled = await compile_recipe(draft, registry, provider, CREDS)
        assert compiled["status"] == "valid", compiled["diagnostics"]
        recipe = Recipe.model_validate(compiled["recipe"])
        assert recipe.steps[0].bindings == {"value": AMOUNT}
        recipes.save(recipe, None)
        recipes.publish(recipe.name, recipe.version)
        run = await engine.start(CREDS, CallerInfo(subject="analyst"), recipe=recipe.name,
                                 question="What is the total?", scope={"date_range": Q3})
        assert run.status == "completed" and run.steps[0].result.status == "success"
        assert run.query_attempts[0].spec.measures == [AMOUNT]
        assert run.query_attempts[0].spec.dimensions == []
    finally:
        engine.jobs.shutdown()


async def test_plain_check_without_isolation_cannot_publish(tmp_path, monkeypatch):
    from decision_layer.methods.assets import AssetError

    monkeypatch.delenv("DL_ISOLATION_SOCKET", raising=False)
    store = MethodAssets(tmp_path, MethodRegistry())
    draft = store.create(CreateRequest(implementation="python", authoring="plain", name="workshop.rank",
                                       label="Ranking", description="Rank one table."), "author")
    result = await store.check(draft["name"], draft["revision"])
    assert result["validation"]["status"] == "fail"
    assert "unavailable" in result["validation"]["message"]
    with pytest.raises(AssetError, match="exact draft"):
        store.publish(draft["name"], RevisionRequest(revision=draft["revision"], reviewed=True), "publisher")


async def test_plain_multitable_draft_publishes_and_runs_declared_periods(tmp_path, cube_meta, monkeypatch):
    import json

    from decision_layer.core.models import CallerInfo, DataInput, PlanStep, RoleSpec
    from decision_layer.methods import isolation, plain
    from decision_layer.methods.isolated_worker import one_job
    from decision_layer.recipes.loader import RecipeStore
    from decision_layer.runs.engine import RunEngine
    from decision_layer.runs.store import MemoryRunStore
    from tests.support.semantic import AMOUNT, CREDS, DT, Q2, Q3
    from tests.unit.test_mixed_handoffs import CompleteQueryProvider

    async def worker(source, tables, options, *, check=False, timeout):
        return one_job({"source": source, "tables": tables, "options": options,
                        "timeout": timeout, "mode": "check" if check else "run"})

    monkeypatch.setattr(isolation, "execute_isolated", worker)
    monkeypatch.setattr(plain, "execute_isolated", worker)
    store = MethodAssets(tmp_path / "methods", MethodRegistry())
    name = "workshop.compare_tables"
    source = "def analyze(current, previous, scale=1):\n    return float((current.value.sum() - previous.value.sum()) * scale)\n"
    draft = store.create(CreateRequest(implementation="python", name=name, authoring="plain",
                                       label="Compare periods", description="Compare two governed tables.",
                                       content=source), "author")
    declaration = {
        "current": DataInput(columns={"value": RoleSpec(kind="measure")}, label="Current", period_parameter="week"),
        "previous": DataInput(columns={"value": RoleSpec(kind="measure")}, label="Previous",
                              period_parameter="comparison_period", period_role="comparison"),
    }
    invalid = await store.check(name, draft["revision"])
    assert invalid["validation"]["status"] == "fail" and "input table" in invalid["validation"]["message"]
    draft = store.save(name, DraftRequest(version=draft["version"], revision=draft["revision"], content=source,
                                         data_inputs=declaration), "author")
    checked = await store.check(name, draft["revision"])
    assert checked["validation"]["status"] == "pass", checked["validation"]
    store.publish(name, RevisionRequest(revision=draft["revision"], reviewed=True), "publisher")
    restored = MethodAssets(tmp_path / "methods", MethodRegistry())
    method = restored.registry.get(name, "0.1.0")
    assert method.registration.input_origin == "author_input_mapping"
    assert method.manifest.data_inputs == declaration
    assert method.manifest.parameters["comparison_period"].type == "date_range"
    recipes = RecipeStore(tmp_path / "recipes", "cube", "local", registry=restored.registry)
    engine = RunEngine(CompleteQueryProvider(cube_meta), recipes, MemoryRunStore(), registry=restored.registry)
    try:
        step = PlanStep(method=name, bindings={"value": AMOUNT}, params={"week": Q3, "comparison_period": Q2})
        run, result = await engine.adhoc(CREDS, CallerInfo(subject="author"), step, {"date_range": Q3}, wait=2)
        assert result.status == "success", result
        run = await engine.store.get(run.id)
        assert [(attempt.label, attempt.spec.time.date_range) for attempt in run.query_attempts] == [
            ("python:current", Q3), ("python:previous", Q2),
        ]
        resolved = json.loads(result.provenance.runtime["python.resolved_inputs"])
        assert resolved["previous"]["time_dimension"] == DT
        assert resolved["current"]["semantic_refs"] == {"value": AMOUNT}
    finally:
        engine.jobs.shutdown()


async def test_legacy_publication_can_be_replaced_without_importing_it(tmp_path, isolated_plain):
    import json

    from decision_layer.methods.assets import AssetConflict, MethodWriteRequest

    name = "workshop.old"
    old_code = "raise RuntimeError('a stored SDK module must never import')"
    legacy = {"name": name, "version": "0.1.0", "implementation": "python",
              "content": old_code, "space": "team-old"}
    (tmp_path / "published.json").write_text(json.dumps([legacy]))
    store = MethodAssets(tmp_path, MethodRegistry())
    assert not store.registry.manifests()
    assert store.history(name) == [legacy]
    bundle = {
        "implementation": "python", "version": "0.2.0", "reviewed": True,
        "content": "def analyze(data):\n    return data\n",
        "skill_markdown": plain_guide(name, "Rank", "Rank values.").replace("0.1.0", "0.2.0"),
        "space": "team-old",
    }
    with pytest.raises(AssetConflict, match="Reload before saving"):
        await store.write_source(name, MethodWriteRequest(**bundle), "author")
    with pytest.raises(AssetConflict, match="retain its implementation and team"):
        await store.write_source(
            name, MethodWriteRequest(**{**bundle, "base_version": "0.1.0", "space": "another-team"}), "author"
        )
    entry = await store.write_source(
        name, MethodWriteRequest(**bundle, base_version="0.1.0"), "author"
    )
    assert store.history(name)[0] == legacy
    assert entry["version"] == "0.2.0"
    restored = MethodAssets(tmp_path, MethodRegistry())
    assert restored.registry.get(name).manifest.space == "team-old"


async def test_managed_frontmatter_is_the_input_source(tmp_path, isolated_plain):
    from decision_layer.core.models import DataInput, RoleSpec
    from decision_layer.methods.assets import AssetError, MethodWriteRequest

    name = "workshop.by_entity"
    guide = """---
name: workshop.by_entity
version: 0.1.0
description: Inspect one row per entity.
data_inputs:
  data:
    entity: unit_id
    minimum_rows: 3
    columns:
      unit_id: {kind: entity}
      score: {kind: measure, data_type: number}
---
Inspect one row per entity.
"""
    source = "def analyze(data):\n    return data\n"
    store = MethodAssets(tmp_path, MethodRegistry())
    request = MethodWriteRequest(implementation="python", version="0.1.0", reviewed=True,
                                 content=source, skill_markdown=guide)
    disagreement = request.model_copy(update={"data_inputs": {
        "data": DataInput(columns={"value": RoleSpec(kind="measure")})
    }})
    with pytest.raises(AssetError, match="matching inputs"):
        await store.write_source(name, disagreement, "author")
    entry = await store.write_source(name, request, "author")
    assert entry["validation"]["manifest"]["requires_capabilities"] == ["entity_grain_queries"]
    assert store.registry.get(name).manifest.data_inputs["data"].minimum_rows == 3
