"""MCP exposure knobs (ADR-032): method allow-list, recipe tools off, relaxed number rule."""
import asyncio
import importlib
from decision_layer.core.models import AnalysisGoal


def test_compact_run_separates_original_intent_from_current_scope(monkeypatch):
    s = load(monkeypatch)
    run = {"id": "reused", "status": "completed", "caller": {"subject": "alice"},
           "plan": {"recipe": "recipe://procedure@1.0.0", "scope": {"date_range": ["2025-04-01", "2025-06-30"]}},
           "recipe_snapshot": {"origin_runs": ["original"], "mode": "pipeline", "semantic_scope": {}}, "steps": [{
               "step": {"method": "query.drilldown", "purpose": "Compare July sales", "bindings": {}, "params": {}},
               "result": {"status": "success", "provenance": {"queries": []}},
           }]}
    compact = s._compact_run(run)
    assert compact["steps"][0]["purpose"] == "Compare July sales"
    assert compact["steps"][0]["purpose_context"] == "source_run"
    assert compact["scope"]["date_range"] == ["2025-04-01", "2025-06-30"]
    assert "current scope" in compact["scope_note"]
    run["steps"][0]["step"]["purpose_context"] = "procedure"
    assert s._compact_run(run)["steps"][0]["purpose_context"] == "procedure"


def load(monkeypatch, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    from decision_layer.mcp import server
    return importlib.reload(server)


def test_default_tools_are_the_core_workflow(monkeypatch):
    s = load(monkeypatch)

    names = {t.name for t in asyncio.run(s.mcp.list_tools())}
    assert names == {
        "get_semantic_catalog", "list_methods", "get_method", "save_method", "archive_method",
        "find_recipes", "get_recipe", "save_recipe", "preview_recipe", "archive_recipe",
        "get_my_permissions", "start_analysis", "list_my_runs", "get_run", "set_run_scope",
        "run_step", "complete_run", "run_skill_query", "get_skill_query", "finish_skill_step",
    }
    assert "list_methods" in s.INSTRUCTIONS and "simple arithmetic" in s.INSTRUCTIONS    # relaxed by default (ADR-032)
    assert "verbatim" in s.INSTRUCTIONS and "Do not shorten" in s.INSTRUCTIONS
    step = next(t for t in asyncio.run(s.mcp.list_tools()) if t.name == "run_step")
    assert {"run_id", "method", "purpose"} <= set(step.input_schema["required"])
    assert "bindings" not in step.input_schema["required"]
    assert {"bindings", "measures", "dimensions", "entity"} <= set(step.input_schema["properties"])


async def test_recipe_candidate_save_and_preview_use_the_canonical_api(monkeypatch):
    from decision_layer.core.models import PlanStep, Recipe
    from decision_layer.service import ScopeIn

    s = load(monkeypatch)
    calls = []
    recipe = Recipe(name="my-procedure", version="1.0.0", title="Orders", description="Inspect orders",
                    mode="pipeline", steps=[PlanStep(method="test.series")])

    async def call(method, path, **kwargs):
        calls.append((method, path, kwargs))
        if path.endswith("/recipe-candidate"):
            return {"recipe": recipe.model_dump(mode="json"), "source_run_id": "run_owned"}
        if path == "/recipes:preview":
            return {"status": "queued", "run_id": "run_preview"}
        return recipe.model_dump(mode="json")

    monkeypatch.setattr(s, "_call", call)
    assert (await s.get_recipe(from_run="run_owned"))["source_run_id"] == "run_owned"
    assert (await s.save_recipe(recipe, base_version="0.9.0", note="Update"))["status"] == "published"
    await s.preview_recipe(recipe.name, recipe.version, ScopeIn(date_range=("2026-03-01", "2026-03-31")))
    assert [(method, path) for method, path, _ in calls] == [
        ("GET", "/runs/run_owned/recipe-candidate"), ("PUT", "/recipes/my-procedure"),
        ("GET", "/recipes/my-procedure"), ("POST", "/recipes:preview"),
    ]
    assert calls[1][2]["json"] == {"recipe": recipe.model_dump(mode="json"), "base_version": "0.9.0", "note": "Update"}
    assert calls[2][2]["params"] == {"version": recipe.version}


async def test_extended_tools_are_opt_in(monkeypatch):
    s = load(monkeypatch, DL_MCP_PROFILE="extended")
    names = [tool.name for tool in await s.mcp.list_tools()]
    assert names.count("rename_run") == names.count("review_run_conclusion") == 1
    assert {"report_analysis_blocked", "prepare_method_proposal", "record_semantic_gap",
            "recheck_semantic_gap", "retry_after_semantic_update", "use_recipe"} <= set(names)
    assert "report_analysis_blocked" in s.INSTRUCTIONS
    monkeypatch.delenv("DL_MCP_PROFILE")
    importlib.reload(s)


def test_blocked_tool_uses_atomic_api_and_returns_web_link(monkeypatch):
    from decision_layer.service import BlockedAnalysisRequest
    s = load(monkeypatch, DL_WEB_URL="https://analytics.example.com/")
    async def call(method, path, **kwargs):
        assert (method, path) == ("POST", "/analyses:blocked")
        assert kwargs["json"]["question"] == "Business question"
        return {"id": "run_saved", "status": "completed", "caller": {}, "plan": {"question": "Business question"}, "steps": []}
    monkeypatch.setattr(s, "_call", call)
    req = BlockedAnalysisRequest(question="Business question", goals=[AnalysisGoal(id="answer", description="Answer")],
        conclusion={"answer": "Unavailable", "goal_outcomes": [{"goal_id": "answer", "status": "unsupported", "reason": "No Method", "reason_code": "method_missing"}]})
    result = asyncio.run(s.report_analysis_blocked(req))
    assert result["run_url"] == "https://analytics.example.com/runs/run_saved"


def test_strict_rule(monkeypatch):
    s = load(monkeypatch, DL_MCP_RULES="strict")
    assert "simple arithmetic" not in s.INSTRUCTIONS and "Never compute" in s.INSTRUCTIONS
    monkeypatch.delenv("DL_MCP_RULES")
    importlib.reload(s)


def test_recipe_list_checks_current_connection_before_recommending(monkeypatch):
    s = load(monkeypatch)
    async def fake_call(method, path, **kwargs):
        if path == "/recipes":
            return [{"name": "previous-source", "version": "1.0.0", "mode": "pipeline", "description": "test",
                     "routing": {"use_for": [], "do_not_use_for": []},
                     "semantic_scope": {"primary_metric": "cube://old/sales/revenue"}}]
        assert method == "POST" and path == "/recipes:validate?live=true"
        return {"error": {"code": "UNKNOWN_SEMANTIC_OBJECT"}}
    monkeypatch.setattr(s, "_call", fake_call)
    result = asyncio.run(s.list_recipes())
    assert result["recipes"][0]["available"] is False
    assert result["recipes"][0]["unavailable_reason"]["code"] == "UNKNOWN_SEMANTIC_OBJECT"


def test_method_execution_only_appends_to_the_requested_run(monkeypatch):
    s = load(monkeypatch)
    seen = {}

    async def fake_call(_method, _path, **kwargs):
        assert _method == "POST" and _path == "/runs/run_test/steps"
        seen.update(kwargs["json"])
        return {"status": "success", "run_id": "run_test"}

    monkeypatch.setattr(s, "_call", fake_call)
    result = asyncio.run(s.run_step("run_test", "query.trend", {"metric": "cube://local/sales/revenue"},
                                   purpose="Check the change", goal_ids=["answer"]))
    assert result["run_id"] == "run_test"
    assert seen["purpose"] == "Check the change" and "question" not in seen


def test_selection_sources_are_executable_templates_not_copied_winners(monkeypatch):
    s = load(monkeypatch)
    result = s._compact_result({"status": "success", "step_id": "groups", "selections": {"ranked_groups": {
        "complete": True, "rank_by": "metric", "direction": "desc",
        "candidates": [{"path": [{"member": "cube://x/orders/group", "value": str(i)}], "score": 100 - i} for i in range(20)]}}})
    assert len(result["selections"]["ranked_groups"]["candidates"]) == 3
    assert result["selections"]["ranked_groups"]["candidate_count"] == 20
    assert result["selection_sources"]["ranked_groups"]["condition"] == {
        "source": "step", "step_id": "groups", "output": "ranked_groups", "select": "first", "project": "condition"}


def test_catalog_keeps_full_definitions_without_search_or_projection(monkeypatch):
    s = load(monkeypatch)
    catalog = {"provider": "cube", "instance": "production", "objects": [
        {"ref": "cube://production/manufacturing/inspection_date", "kind": "time_dimension",
         "data_type": "time", "title": "Inspection date", "description": "Definition " * 30,
         "metadata": {"suggestedDateRange": ["2025-01-01", "2025-06-30"],
                      "calendarType": "mapped", "unit": "calendar day"}},
        {"ref": "cube://production/sales/revenue", "kind": "measure", "data_type": "number",
         "title": "Revenue", "metric_kind": "additive"},
    ], "hierarchies": {"cube://production/sales/geography": ["cube://production/sales/region"]}}

    async def fake_call(method, path, **kwargs):
        assert (method, path, kwargs) == ("GET", "/semantic/catalog", {})
        return catalog

    monkeypatch.setattr(s, "_call", fake_call)
    assert asyncio.run(s.get_semantic_catalog()) == catalog
    tool = next(tool for tool in asyncio.run(s.mcp.list_tools()) if tool.name == "get_semantic_catalog")
    assert not tool.input_schema.get("properties")
    assert not hasattr(s, "search_semantic")


def test_catalog_preserves_source_authorization_failure(monkeypatch):
    s = load(monkeypatch)
    error = {"error": {"code": "UNAUTHENTICATED", "message": "A Cube user token is required."}}

    async def call(method, path, **kwargs):
        return error

    monkeypatch.setattr(s, "_call", call)
    assert asyncio.run(s.get_semantic_catalog()) == error


def test_recipe_free_analysis_starts_one_open_run(monkeypatch):
    s = load(monkeypatch)
    seen = {}

    async def fake_call(_method, _path, **kwargs):
        seen.update(kwargs["json"])
        return {"id": "run_test", "status": "open", "steps": [], "caller": {"subject": "alice"},
                "error": None,
                "plan": {"question": kwargs["json"]["question"], "recipe": None,
                         "scope": kwargs["json"]["scope"]}}

    monkeypatch.setattr(s, "_call", fake_call)
    result = asyncio.run(s.start_analysis("Which payment type is largest?", ["2026-06-01", "2026-06-30"], goals=[AnalysisGoal(id="answer", description="Find largest payment type")]))
    assert result["run_id"] == "run_test" and result["status"] == "open"
    assert seen["recipe"] is None and seen["question"] == "Which payment type is largest?"
    assert seen["scope"]["date_range"] == ["2026-06-01", "2026-06-30"]


def test_step_purpose_is_forwarded_as_intent(monkeypatch):
    s = load(monkeypatch)
    seen = {}

    async def fake_call(_method, _path, **kwargs):
        seen.update(kwargs["json"])
        return {"status": "success", "run_id": "run_test"}

    monkeypatch.setattr(s, "_call", fake_call)
    asyncio.run(s.run_step("run_test", "query.trend", {"metric": "cube://local/sales/revenue"},
                           purpose="Check how revenue changed over time", goal_ids=["answer"]))
    assert seen["purpose"] == "Check how revenue changed over time"


def test_conclusion_and_known_model_are_forwarded_without_guessing(monkeypatch):
    from decision_layer.core.models import ExecutionAuthor, RunConclusion, RunFinding
    from mcp.types import InitializeRequestParams
    from types import SimpleNamespace
    s = load(monkeypatch)
    seen = {}
    async def fake_call(_method, _path, **kwargs):
        seen.update(kwargs["json"])
        return {}
    monkeypatch.setattr(s, "_call", fake_call)
    params = InitializeRequestParams.model_validate({"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test-client", "version": "1.0"}})
    ctx = SimpleNamespace(session=SimpleNamespace(client_params=params))
    asyncio.run(s.complete_run("run_test", conclusion=RunConclusion(answer="Short answer", findings=[RunFinding(text="Finding", step_indices=[0])]), author=ExecutionAuthor(model_id="known-model"), ctx=ctx))
    assert seen["conclusion"]["findings"][0]["step_indices"] == [0]
    assert seen["author"]["client_source"] == "protocol"
    assert seen["author"]["model_id"] == "known-model" and "model_revision" not in seen["author"]
    tools = asyncio.run(s.mcp.list_tools())
    schema = next(tool.input_schema for tool in tools if tool.name == "complete_run")
    assert "ctx" not in schema["properties"] and "conclusion" in schema["properties"]
    assert "conclusion" in schema["required"]
    assert "complete_run(summary)" not in s.INSTRUCTIONS
    assert s._author(None, None) is None


def test_restricted_profile(monkeypatch):
    s = load(monkeypatch, DL_MCP_METHODS="query.drilldown,query.trend", DL_MCP_RECIPES="off",
             DL_MCP_RULES="relaxed")
    names = {t.name for t in asyncio.run(s.mcp.list_tools())}
    assert "start_run" not in names and "list_recipes" not in names and "run_method" not in names
    assert {"start_analysis", "run_step"} <= names
    assert "complete_run" in names
    assert not {"get_recipe", "save_recipe", "preview_recipe", "archive_recipe"} & names
    out = asyncio.run(s.start_analysis("How did sales change?", goals=[], recipe="weekly@1.0.0"))
    assert out["error"]["code"] == "RECIPE_NOT_EXPOSED"
    assert "simple arithmetic" in s.INSTRUCTIONS and "causal.cem" not in s.INSTRUCTIONS
    assert "list_recipes" not in s.INSTRUCTIONS
    r = asyncio.run(s.run_step("run_test", "query.compare", {"metric": "x"}, purpose="Compare", goal_ids=["answer"]))
    assert r["error"]["code"] == "METHOD_NOT_EXPOSED"
    monkeypatch.delenv("DL_MCP_METHODS")
    monkeypatch.delenv("DL_MCP_RECIPES")
    monkeypatch.delenv("DL_MCP_RULES")
    importlib.reload(s)


def test_semantic_input_maps_forward_to_canonical_run_step(monkeypatch):
    s = load(monkeypatch)
    seen = {}
    async def fake_call(_method, _path, **kwargs):
        assert _method == "POST" and _path == "/runs/run_test/steps"
        seen.update(kwargs["json"])
        return {"status": "success", "run_id": "run_test"}
    monkeypatch.setattr(s, "_call", fake_call)
    asyncio.run(s.run_step("run_test", "stats.ols", measures={"outcome": "cube://local/sales/value"},
        dimensions={"features": ["cube://local/sales/category"]}, entity="cube://local/sales/id",
        purpose="Inspect association", goal_ids=["answer"]))
    assert seen["bindings"] == {} and seen["measures"] == {"outcome": "cube://local/sales/value"}
    assert seen["dimensions"] == {"features": ["cube://local/sales/category"]}
    assert seen["entity"] == "cube://local/sales/id"


def test_method_listing_uses_shared_api_and_profile(monkeypatch):
    s = load(monkeypatch, DL_MCP_METHODS="query.aggregate", DL_LOCALE="en")
    async def call(method, path, **kwargs):
        assert method == "GET"
        def manifest(name):
            return {"name": name, "description": "Reviewed analysis",  "roles": {}}
        if path == "/methods/query.aggregate":
            return manifest("query.aggregate")
        assert path == "/methods"
        return [manifest("query.aggregate"), manifest("stats.ols")]
    monkeypatch.setattr(s, "_call", call)
    result = asyncio.run(s.list_methods())
    assert [method["name"] for method in result["methods"]] == ["query.aggregate"]
    assert "interpretation" not in result["methods"][0]
    assert "interpretation" not in asyncio.run(s.get_method("query.aggregate"))
    assert not hasattr(s, "find_methods")
    monkeypatch.delenv("DL_MCP_METHODS")
    importlib.reload(s)


def test_cached_goal_schema_stays_compatible_at_mcp_boundary(monkeypatch):
    import json

    import pytest
    from pydantic import ValidationError

    s = load(monkeypatch)
    tool_map = {tool.name: tool for tool in asyncio.run(s.mcp.list_tools())}
    for name in ("find_recipes", "start_analysis"):
        assert '"interpretation"' not in json.dumps(tool_map[name].input_schema)

    captured = []

    async def call(method, url, **kwargs):
        captured.append(kwargs["json"])
        return {}

    monkeypatch.setattr(s, "_call", call)
    monkeypatch.setattr(s, "_author", lambda author, ctx: None)
    legacy = {"id": "outbound", "description": "Observed change", "interpretation": "descriptive"}
    asyncio.run(s.mcp.call_tool("find_recipes", {"question": "Weekly orders", "goals": [legacy]}))
    asyncio.run(s.mcp.call_tool("start_analysis", {"recipe": "weekly-review", "question": "Weekly orders", "goals": [legacy]}))
    assert [call["goals"] for call in captured] == [
        [{"id": "outbound", "description": "Observed change", "semantic_refs": [], "required_capabilities": []}],
        [{"id": "outbound", "description": "Observed change", "semantic_refs": [], "required_capabilities": []}],
    ]
    with pytest.raises(ValidationError):
        s.MCPAnalysisGoal.model_validate({**legacy, "arbitrary_field": 1})
    with pytest.raises(ValidationError):
        s.MCPAnalysisGoal.model_validate({**legacy, "interpretation": "unrecognized"})
    with pytest.raises(ValidationError):
        AnalysisGoal.model_validate(legacy)


async def test_authoring_tools_save_canonical_active_recipe_and_method_sources(monkeypatch, tmp_path):
    import httpx
    from decision_layer.api.app import create_app
    from decision_layer.core.models import PlanStep, Recipe, SemanticScope
    from decision_layer.methods.assets import MethodWriteRequest
    from decision_layer.settings import Settings
    from examples.methods.authoring.sample_data import METRIC, fixture_provider

    server = load(monkeypatch)
    app = create_app(Settings(
        database_url="memory", recipes_dir=str(tmp_path / "recipes"),
        method_assets_dir=str(tmp_path / "methods"), allow_method_editing=True,
        allow_service_credentials=True, cube_api_secret="test-secret-at-least-32-characters",
    ), fixture_provider())
    calls = []

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
        async def call(method, path, **kwargs):
            calls.append((method, path))
            response = await client.request(method, path, **kwargs)
            return response.json() if response.content else {"status": response.status_code}

        monkeypatch.setattr(server, "_call", call)
        name = "team.uat_lookup"
        source = (
            f"---\nname: {name}\nversion: 0.1.0\ndescription: Inspect a metric\n"
            "query_execution: true\n---\nInspect the bound metric.\n"
        )
        request = MethodWriteRequest(implementation="skill", label="Lookup", description="Inspect a metric",
                                     content=source, version="0.1.0", base_version=None)
        assert (await server.save_method(name, request))["version"] == "0.1.0"
        assert (await server.get_method(name, source=True))["content"] == source
        conflict = await server.save_method(name, request.model_copy(update={"version": "0.2.0"}))
        assert "error" in conflict

        recipe = Recipe(name="uat-lookup", version="0.1.0", status="draft", mode="pipeline",
                        title="Inspect a metric", description="Inspect a metric", semantic_scope=SemanticScope(primary_metric=METRIC),
                        steps=[PlanStep(id="lookup", method=name, method_version="0.1.0", bindings={"metric": METRIC})])
        out = await server.save_recipe(recipe=recipe)
        assert out["status"] == "published" and out["version"] == "0.1.0"
        assert (await server.get_recipe(recipe.name))["version"] == out["version"]
        assert "error" in await server.save_recipe(recipe=recipe.model_copy(update={"status": "published"}))
        assert ("PUT", "/methods/team.uat_lookup/source") in calls
        assert ("PUT", "/recipes/uat-lookup") in calls
        assert ("POST", "/recipes:compile") not in calls
        assert (await server.archive_method(name, "0.1.0"))["status"] == 204
        assert (await server.get_method(name, version="0.1.0", source=True))["content"] == source
