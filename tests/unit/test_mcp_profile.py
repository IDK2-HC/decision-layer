"""MCP exposure knobs (ADR-032): method allow-list, recipe tools off, relaxed number rule."""
import asyncio
import importlib

import pytest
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


@pytest.mark.parametrize(
    ("locale", "link", "details", "step_label"),
    [
        ("en", "Open Decision Layer Run", "Verification details", "Step 2"),
        ("ko", "Decision Layer Run 열기", "검증 내역", "2단계"),
    ],
)
def test_completed_run_has_localized_display_labels_and_evidence(
    monkeypatch, locale, link, details, step_label
):
    from decision_layer.i18n import reset_locale, set_locale

    monkeypatch.setenv("DL_WEB_URL", "https://demo.example/ui")
    token = set_locale(locale)
    try:
        from decision_layer.mcp.presentation import _compact_run

        def step(step_id, purpose):
            return {
                "step": {"id": step_id, "method": "internal.compare_sales", "purpose": purpose,
                         "bindings": {}, "params": {}},
                "result": {"status": "success", "provenance": {"queries": []}},
            }

        run = {
            "id": "run_demo",
            "status": "completed",
            "caller": {},
            "plan": {"recipe": "recipe://sales-review@1.0.0"},
            "recipe_snapshot": {"title": "주간 매출 검토", "mode": "pipeline", "semantic_scope": {}},
            "steps": [
                step("step_1", "고객군별 매출 비교 @sales.net_amount"),
                step("step_2", "internal.compare_sales"),
            ],
            "verified_checks": [{"code": "PERIOD_COMPLETE"}],
            "unverified_or_missing": [{"code": "MISSING_DATA"}],
        }
        compact = _compact_run(run)
        assert compact["recipe_title"] == "주간 매출 검토"
        assert [entry["step_label"] for entry in compact["steps"]] == ["고객군별 매출 비교", step_label]
        assert compact["steps"][0]["method"] == "internal.compare_sales"
        assert compact["unverified_or_missing"] == run["unverified_or_missing"]
        assert compact["presentation"]["run_link"] == f"[{link}](https://demo.example/ui/runs/run_demo)"
        evidence = compact["presentation"]["verification_details"]
        assert evidence.startswith(f"<details>\n<summary>{details}</summary>")
        assert evidence.endswith("</details>")
        assert "MISSING_DATA" not in evidence
        assert "presentation" not in _compact_run({**run, "status": "open"})
    finally:
        reset_locale(token)


def test_default_tools_are_the_core_workflow(monkeypatch):
    from decision_layer.i18n import catalog

    monkeypatch.delenv("DL_LOCALE", raising=False)
    monkeypatch.delenv("ANALYTICA_LOCALE", raising=False)
    s = load(monkeypatch)

    names = {t.name for t in asyncio.run(s.mcp.list_tools())}
    assert names == {
        "get_semantic_catalog", "list_methods", "get_method", "save_method", "archive_method", "check_authoring",
        "find_recipes", "get_recipe", "save_recipe", "preview_recipe", "archive_recipe",
        "get_my_permissions", "start_analysis", "query_cube", "list_my_runs", "get_run", "set_run_scope",
        "run_step", "complete_run", "run_skill_query", "get_skill_query", "finish_skill_step",
    }
    assert not hasattr(s, "report_analysis_blocked")
    assert not hasattr(s, "review_run_conclusion")
    assert s.LOCALE == "ko"
    assert "list_methods" in s.INSTRUCTIONS
    for section in ("numbers_relaxed", "record_question", "authoring_cube_gate", "recipe_authoring_approval"):
        assert catalog("ko")[s.SECTIONS[section]] in s.INSTRUCTIONS
    step = next(t for t in asyncio.run(s.mcp.list_tools()) if t.name == "run_step")
    assert {"run_id", "method", "purpose"} <= set(step.input_schema["required"])
    assert "bindings" not in step.input_schema["required"]
    assert {"bindings", "measures", "dimensions", "entity"} <= set(step.input_schema["properties"])


@pytest.mark.parametrize("locale", ["en", "ko"])
def test_mcp_authoring_workflow_and_tool_descriptions(monkeypatch, locale):
    from decision_layer.i18n import catalog
    from decision_layer.mcp import server

    try:
        with monkeypatch.context() as settings:
            s = load(settings, DL_LOCALE=locale, DL_MCP_RECIPES="on")
            instructions = s.instructions()
            tools = {tool.name: tool.description for tool in asyncio.run(s.mcp.list_tools())}
            assert s.LOCALE == locale
            assert instructions == s.INSTRUCTIONS
            sections = ("proceed", "authoring_choice", "authoring_cube_gate", "recipe_authoring_approval",
                        "recipe_authoring_qa", "run_presentation", "direct_query")
            descriptions = ("save_method", "save_recipe", "preview_recipe", "query_cube")
            translated = catalog("ko")
            for name in sections:
                msgid = s.SECTIONS[name]
                assert (translated[msgid] if locale == "ko" else msgid) in instructions
                if locale == "ko":
                    assert msgid not in instructions
            for name in descriptions:
                msgid = s.DOCS[name]
                assert tools[name] == (translated[msgid] if locale == "ko" else msgid)

            for marker in (
                "get_my_permissions", "find_recipes", "list_methods", 'get_method(name="authoring")',
                "get_semantic_catalog",
                "required_semantic_refs", "reviewed=true", "method.base_version", "save_recipe",
                "preview_recipe", "start_analysis", "run_skill_query", "finish_skill_step",
                "complete_run", "get_run", "/ui/methods/", "/ui/recipes/", "/ui/runs/",
            ):
                assert marker in instructions
            if locale == "en":
                assert "semantic model is ready" in instructions and "copyable request" in instructions
                assert "Call save_recipe with trial only after separate explicit approval" in instructions
                assert "confirm the flow first" in instructions and "exact @Cube references and links" in instructions
                assert "reviewed=true only for the exact approved Python source" in instructions
                assert "Stop if any definition is missing" in instructions and "then retest" in instructions
                assert "Approval 1" not in instructions and "Approval 2" not in instructions
            else:
                assert "의미 모델" in instructions and "복사용 요청문" in instructions
                assert "별도 명시 저장 승인 후에만 save_recipe에 trial" in instructions
                assert "흐름을 먼저 확인" in instructions and "정확한 @Cube·단계 연결" in instructions
                assert "정확히 승인된 Python 소스에만 reviewed=true" in instructions
                assert "정의가 없으면 중단" in instructions and "다시 시험" in instructions
                assert "승인 ①" not in instructions and "승인 ②" not in instructions
            expected_tool_markers = {
                "save_method": ("get_method", "required_semantic_refs", "method.base_version", "method.reviewed=true"),
                "save_recipe": ("required_semantic_refs", "base_version", "trial", "get_run", "QA"),
                "preview_recipe": ("get_run", "name", "version", "draft", "scope", "finish_skill_step"),
            }
            for name, markers in expected_tool_markers.items():
                for marker in markers:
                    assert marker in tools[name]
    finally:
        importlib.reload(server)


@pytest.mark.parametrize("profile", ["on", "off"])
@pytest.mark.parametrize(("locale", "listing", "guide_prompt", "early_rules", "graph_rules"), [
    ("en", "names, short purposes and tool types",
     'Before replying to a Recipe design review or explaining one Recipe, read get_method(name="authoring").', (
        "confirmed output-to-input mappings or declared conditions. Leave independent steps unconnected.",
        "use a numbered list, ask only for that input and hold the save question",
        "Save the reviewed source and analysis procedure?",
    ), (
        "graph in business terms",
        "Mermaid with verified rendering or a vertical text graph in terminals",
        "a numbered list with the same step IDs and a question about the missing input",
        "caller-visible get_recipe and prefer compiled_plan.handoffs, including []",
        "Never run it just to explain it",
        "preview_recipe with draft",
        "show the result table and end the same reply with next.question",
    )),
    ("ko", "이름, 짧은 용도, 도구 유형",
     'Recipe 설계나 단건 설명 전 get_method(name="authoring")으로 가이드를 읽으세요.', (
        "확인한 출력→입력 또는 명시 조건에만 그리세요. 독립 단계는 연결하지 마세요.",
        "번호 목록으로 그 입력만 묻고 저장 질문을 보류하세요.",
        "검토한 원본과 분석 절차를 저장할까요?",
    ), (
        "현업 용어의 그래프",
        "렌더링을 확인한 Mermaid나 터미널의 세로 text 그래프",
        "같은 단계 ID의 번호 목록과 입력 확인 질문",
        "호출자에게 보이는 get_recipe의 compiled_plan.handoffs([] 포함)",
        "설명용 Run은 실행하지 마세요",
        "preview_recipe의 draft 시험",
        "결과표를 보여 주고 같은 답변의 마지막 줄에 next.question",
    )),
])
def test_graph_instructions_cover_reviews_and_single_recipe_only(
    monkeypatch, locale, listing, guide_prompt, early_rules, graph_rules, profile,
):
    from decision_layer.mcp import server

    try:
        with monkeypatch.context() as settings:
            s = load(settings, DL_LOCALE=locale, DL_MCP_RECIPES=profile)
            assert listing in s.INSTRUCTIONS
            if profile == "on":
                assert guide_prompt in s.INSTRUCTIONS[:2048]
                assert s.INSTRUCTIONS.count(guide_prompt) == 1
            else:
                assert guide_prompt not in s.INSTRUCTIONS
            for rule in early_rules:
                assert (rule in s.INSTRUCTIONS[:2048]) == (profile == "on")
            for rule in graph_rules:
                assert (rule in s.INSTRUCTIONS) == (profile == "on")
    finally:
        importlib.reload(server)


@pytest.mark.parametrize("plan_state", ["compiled", "empty", "legacy"])
async def test_saved_recipe_detail_preserves_caller_visible_handoffs(monkeypatch, plan_state):
    s = load(monkeypatch)
    handoff = {
        "from_step_id": "change", "to_step_id": "detail", "output": "rate",
        "target_input": "change_rate", "member": None, "kind": "port",
    }
    compiled_handoffs = {"compiled": [handoff], "empty": [], "legacy": None}
    recipe = {
        "name": "weekly-review", "version": "1.0.0", "status": "published",
        "steps": [
            {"id": "change", "method": "team.revenue_change"},
            {"id": "detail", "method": "analysis.drilldown"},
        ],
        "compiled_plan": {"handoffs": compiled_handoffs[plan_state]},
        "handoffs": [{**handoff, "output": "previous_rate"}],
    }
    calls = []

    async def call(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return recipe

    monkeypatch.setattr(s, "_call", call)
    assert await s.get_recipe(recipe["name"], recipe["version"]) == recipe
    assert calls == [("GET", "/recipes/weekly-review", {"params": {"version": "1.0.0"}})]


async def test_authoring_tools_refuse_missing_cube_refs_without_saving(monkeypatch):
    from decision_layer.core.models import PlanStep, Recipe
    from decision_layer.methods.assets import MethodWriteRequest

    s = load(monkeypatch)
    recipe = Recipe(name="authoring-test", version="1.0.0", title="Orders", description="Inspect orders",
                    mode="pipeline", steps=[PlanStep(method="test.series")])
    source = MethodWriteRequest(implementation="skill", version="1.0.0", content="# Orders")
    missing = "cube://local/orders/missing"
    existing = "cube://local/orders/total"
    calls = []

    async def call(verb, path, **kwargs):
        calls.append((verb, path))
        return {"objects": [{"ref": existing}]} if verb == "GET" else {"status": "published"}

    monkeypatch.setattr(s, "_call", call)
    for result in (await s.save_method("test.series", source, [missing]),
                   await s.save_recipe(recipe, required_semantic_refs=[missing])):
        assert result["error"]["code"] == "AUTHORING_CUBE_FIELDS_MISSING"
        assert result["error"]["details"]["missing_refs"] == [missing]
    assert calls == [("GET", "/semantic/catalog")] * 2
    assert (await s.save_method("test.series", source, [existing]))["status"] == "published"
    assert (await s.save_recipe(recipe, required_semantic_refs=[existing]))["status"] == "published"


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

    scope = ScopeIn(date_range=("2026-03-01", "2026-03-31"))
    assert "error" in await s.preview_recipe(name=recipe.name, version="9.0.0", scope=scope)
    assert calls[-1] == ("GET", "/recipes/my-procedure", {"params": {"version": "9.0.0"}})


async def test_draft_preview_rejects_disallowed_profile_without_dispatch(monkeypatch):
    from decision_layer.core.models import PlanStep, Recipe
    from decision_layer.service import ScopeIn

    s = load(monkeypatch)
    draft = Recipe(name="trial", version="1.0.0", description="Trial", mode="pipeline",
                   steps=[PlanStep(method="test.lookup")])
    scope = ScopeIn(date_range=("2026-03-01", "2026-03-31"))

    async def unexpected(*args, **kwargs):
        pytest.fail("an invalid draft reached the API")

    monkeypatch.setattr(s, "_call", unexpected)
    monkeypatch.setattr(s, "RECIPES", False)
    assert (await s.preview_recipe(draft=draft, scope=scope))["error"]["code"] == "RECIPE_NOT_EXPOSED"
    monkeypatch.setattr(s, "RECIPES", True)
    monkeypatch.setattr(s, "METHODS", {"test.series"})
    assert (await s.preview_recipe(draft=draft, scope=scope))["error"]["code"] == "METHOD_NOT_EXPOSED"


def test_strict_rule(monkeypatch):
    s = load(monkeypatch, DL_MCP_RULES="strict", DL_LOCALE="en")
    assert "simple arithmetic" not in s.INSTRUCTIONS and "Never compute" in s.INSTRUCTIONS
    monkeypatch.delenv("DL_MCP_RULES")
    importlib.reload(s)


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
             DL_MCP_RULES="relaxed", DL_LOCALE="en")
    names = {t.name for t in asyncio.run(s.mcp.list_tools())}
    assert "start_run" not in names and "list_recipes" not in names and "run_method" not in names
    assert "query_cube" not in names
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
    from tests.support.sample_data import METRIC, fixture_provider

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
        guide = await server.get_method(name="authoring")
        assert "이 분석을 저장할까요, 아니면 조건을 바꿔 다시 시험할까요?" in guide["markdown"]
        graph = guide["markdown"].split("### Graph view for reviews and saved Recipes", 1)[1]
        graph_prose = " ".join(graph.split())
        assert "numbered list using the same step IDs" in graph_prose
        assert "without aligning Korean text in columns" in graph_prose
        assert "non-null, including `[]`" in graph
        draft, saved, empty = [block.split("\n```", 1)[0] for block in graph.split("```text\n")[1:]]
        handoff = "v 선택 상품 -> 비교 대상"
        assert "초안" in draft and handoff in draft
        assert "저장 v1.0.0" in saved and handoff in saved
        assert "저장 v1.0.0" in empty and "->" not in empty and "|" not in empty
        assert all("analysis." not in block and "@sales" not in block and "selected_group" not in block
                   for block in (draft, saved, empty))
        assert "technical review" in graph_prose
        assert "prefer Mermaid when the client is known to render it" in graph_prose
        assert "Leave independent steps unconnected, including separate current and previous period totals." in graph_prose
        assert "미정 값" not in draft
        assert "미정 값 · 분석 기간" in graph
        waiting = graph.split("#### Draft waiting for a required mapping", 1)[1].split("#### Save review", 1)[0]
        assert "1. `contribution`" in waiting and "2. `compare`" in waiting and "3. `inventory`" in waiting
        assert "```text" not in waiting and "->" not in waiting and "→" not in waiting and "|" not in waiting
        assert "대기 사유" in waiting
        assert waiting.rstrip().endswith("출고 제품코드와 WMS 품목코드의 대응표나 확인된 연결 키를 알려주시겠어요?")
        assert "저장을 승인" not in waiting
        save_review = graph.split("#### Save review", 1)[1].split("#### Saved Recipe example", 1)[0]
        assert "required mappings are ready" in save_review
        assert "graph and key items first" in " ".join(save_review.split()).split("full proposed `SKILL.md`")[0]
        question = "검토한 원본과 분석 절차를 저장할까요?"
        assert question not in waiting
        assert save_review.index("analytical") < save_review.index("connections") < save_review.index(question)
        assert save_review.rstrip().endswith(question)
        assert "result table and end the same reply with the tool's `next.question`" in " ".join(guide["markdown"].split())
        assert 'trial={"run_id": run_id, "scope": scope_from_get_run}' in guide["markdown"]
        assert "승인 ①" not in guide["markdown"] and "승인 ②" not in guide["markdown"]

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


async def test_start_analysis_advertises_and_forwards_canonical_filters(monkeypatch):
    from decision_layer.core.models import Filter

    server = load(monkeypatch)
    tool = next(tool for tool in await server.mcp.list_tools() if tool.name == "start_analysis")
    schema = tool.input_schema
    assert "filters" in schema["properties"]
    assert "Filter" in schema["$defs"]
    assert set(schema["$defs"]["Filter"]["properties"]) == {"member", "operator", "values"}
    import json
    operator = schema["$defs"]["Filter"]["properties"]["operator"]
    assert '"equals"' in json.dumps(operator) and '"in"' not in json.dumps(operator)

    seen = []
    async def call(method, path, **kwargs):
        seen.append((method, path, kwargs["json"]["scope"]["filters"]))
        return {"error": {"code": "TEST", "message": "fixture"}}

    monkeypatch.setattr(server, "_call", call)
    filters = [Filter(member="cube://local/sales/part", operator="equals", values=["A", "B"])]
    await server.start_analysis("Compare parts", goals=[], filters=filters)
    assert seen == [("POST", "/runs", [filters[0].model_dump(mode="json")])]
