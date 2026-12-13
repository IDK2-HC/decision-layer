"""End-to-end checks of the no-write authoring path and ordinary publication."""

from copy import deepcopy

import httpx
import pytest

from decision_layer.api.app import create_app
from decision_layer.core.models import CallerInfo
from decision_layer.settings import Settings
from tests.support.semantic import CHANNEL, COUNT, DT, Q2, Q3, FakeProvider


IDENTITY = "Canary body must never appear in the default review."


def skill(name, *, version="1.0.0", fields="", compare=False, title="주문 실적 조회"):
    return (f'---\nname: {name}\nversion: "{version}"\nlabel: {title}\n'
            f'description: 출고 실적을 확인합니다. 품목별 변화도 확인합니다.\n{fields}'
            + ("require_matched_comparison: true\n" if compare else "")
            + f"query_execution: true\n---\n{IDENTITY}\n")


@pytest.fixture
def proposals():
    methods = []
    for index in range(5):
        name = f"fixture.stage_{index}"
        declaration = {"implementation": "skill", "version": "1.0.0", "content": skill(name, compare=index == 2)}
        methods.append({"name": name, "method": declaration, "required_semantic_refs": [COUNT, DT]})
    steps = [
        {"id": f"stage_{index}", "method": methods[index % 5]["name"], "method_version": "1.0.0",
         "purpose": f"{index + 1}번째 주문 실적 비교 결과를 확인합니다.",
         "bindings": {"metric": COUNT},
         "params": {"comparison": list(Q2)} if index == 2 else {}}
        for index in range(6)
    ]
    recipe = {"name": "synthetic-review", "title": "주문 실적 검토", "version": "1.0.0", "mode": "pipeline",
              "description": "Six synthetic checks", "steps": steps}
    return {"methods": methods, "recipe": recipe, "phase": "before_save",
            "scope": {"date_range": Q3, "time_dimension": DT}}


@pytest.fixture
def local(tmp_path, cube_meta):
    provider = FakeProvider(cube_meta)
    settings = Settings(database_url="memory", recipes_dir=str(tmp_path / "recipes"),
                        method_assets_dir=str(tmp_path / "methods"), allow_method_editing=True,
                        allow_service_credentials=True, cube_api_secret="synthetic-secret-at-least-32-characters")
    app = create_app(settings, provider)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost",
                             headers={"Accept-Language": "ko"}), app, provider


def bytes_in(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


async def test_authoring_bundle_is_read_only_and_resumable(proposals, local, tmp_path):
    client, app, provider = local
    installed = app.state.method_assets.registry.copy()
    canary = bytes_in(tmp_path)
    async with client:
        first = (await client.post("/authoring:check", json=proposals)).json()
        assert first["status"] == "valid", first
        assert len(first["publication_order"]) == 5
        assert first["markdown"].startswith("```mermaid\n")
        assert "| 단계 | 받는 값 | 하는 일 | 남기는 것 |" in first["markdown"]
        assert first["markdown"].endswith("이 검토 사본 그대로 팀에 저장할까요?")
        assert all(word not in str(first) for word in ("cube://", "@", IDENTITY, "fixture.stage", "method.py"))
        assert first["markdown"].count("?") == 1
        request_source = {**proposals, "source": "all", "expected_review_sha256": first["review_sha256"]}
        exact = (await client.post("/authoring:check", json=request_source)).json()
        assert exact["method_sources"][0]["method"]["content"] == proposals["methods"][0]["method"]["content"]
        assert len(exact["recipe_source"]["steps"]) == 6
        assert exact["recipe_source"]["compiled_plan"]["handoffs"] == []
        assert app.state.method_assets.registry._versions == installed._versions
        assert bytes_in(tmp_path) == canary and provider.calls == 0
        assert (await client.get("/runs")).json() == []
        bad_source = {**request_source, "expected_review_sha256": "0" * 64}
        assert (await client.post("/authoring:check", json=bad_source)).status_code == 409

        sources = exact["method_sources"]
        for index in first["publication_order"][:2]:
            item = sources[index - 1]
            response = await client.put(f'/methods/{item["name"]}/source', json=item["method"])
            assert response.status_code == 200, response.text
        retry = (await client.post("/authoring:check", json=proposals)).json()
        assert retry["review_sha256"] == first["review_sha256"]
        assert [method["status"] for method in retry["methods"]].count("published") == 2

        stale = deepcopy(proposals)
        stale["methods"][0]["method"]["content"] += "A changed statement.\n"
        refused = (await client.post("/authoring:check", json=stale)).json()
        assert refused["status"] == "blocked"
        assert "METHOD_VERSION_CONFLICT" in str(refused)
        assert "저장할까요?" not in refused["markdown"]
        for item in sources[2:]:
            response = await client.put(f'/methods/{item["name"]}/source', json=item["method"])
            assert response.status_code == 200, response.text

        recipe_path = f'/recipes/{proposals["recipe"]["name"]}'
        save = {"recipe": exact["recipe_source"], "expected_plan_fingerprint": first["plan_fingerprint"]}
        assert (await client.put(recipe_path, json={**save, "expected_plan_fingerprint": "0" * 64})).status_code == 409
        assert (await client.get(recipe_path)).status_code == 404
        published = await client.put(recipe_path, json=save)
        assert published.status_code == 200, published.text
        assert published.json()["compiled_plan"]["fingerprint"] == first["plan_fingerprint"]
        final = (await client.post("/authoring:check", json=proposals)).json()
        assert final["recipe_status"] == "published"
        assert final["review_sha256"] == first["review_sha256"]
        assert "저장할까요?" not in final["markdown"]
        assert provider.calls == 0


async def test_authoring_reports_multiple_distinct_errors_without_source(proposals, local, tmp_path):
    client, app, provider = local
    canary = bytes_in(tmp_path)
    proposals["methods"][0]["name"] = "bad"
    proposals["methods"][1]["method"]["content"] = skill("fixture.stage_1").replace('version: "1.0.0"\n', "")
    proposals["methods"][2]["method"]["content"] = skill("fixture.stage_2", fields="parameters: {}\n", compare=True)
    async with client:
        supplied = (await client.post("/authoring:check", json=proposals)).json()
    assert supplied["status"] == "blocked"
    assert [(d["code"], d.get("method"), d.get("path")) for d in supplied["diagnostics"][:3]] == [
        ("METHOD_NAME_INVALID", 1, "name"), ("METHOD_DECLARATION_INVALID", 2, "header.version"),
        ("METHOD_COMPARISON_INVALID", 3, "header.parameters.comparison"),
    ]
    assert "```mermaid" not in supplied["markdown"] and "→" not in supplied["markdown"]
    assert "저장할까요?" not in supplied["markdown"] and IDENTITY not in str(supplied)
    assert bytes_in(tmp_path) == canary and provider.calls == 0


async def test_python_static_precheck_precedes_worker_and_validates_on_retry(local, monkeypatch):
    from decision_layer.methods import isolation

    client, app, provider = local
    calls = []

    async def execute(content, *args, **kwargs):
        calls.append(content)
        assert kwargs["check"]
        return {"parameters": [{"name": "data", "required": True}]}

    monkeypatch.setattr(isolation, "execute_isolated", execute)
    content = "raise RuntimeError('never imported by the preflight')\ndef analyze(data):\n    return data\n"
    name = "fixture.identity"
    guide = f'---\nname: {name}\nversion: "1.0.0"\nlabel: 주문 수 확인\ndescription: Count orders.\n---\nReview supplied totals.'
    method = {"implementation": "python", "content": content, "skill_markdown": guide, "version": "1.0.0"}
    proposal = {"phase": "before_save", "methods": [{"name": name, "method": method}]}
    async with client:
        receipt = (await client.post("/authoring:check", json=proposal)).json()
        assert receipt["status"] == "valid", receipt
        assert calls == []
        saved = {"reviewed": True, **method, "expected_definition_sha256": receipt["methods"][0]["definition_sha256"]}
        changed = {**saved, "content": content + "# changed\n"}
        wrong = await client.put(f"/methods/{name}/source", json=changed)
        assert wrong.status_code == 409 and not calls, wrong.text
        accepted = await client.put(f"/methods/{name}/source", json=saved)
        assert accepted.status_code == 200 and calls == [content], accepted.text
        proposal["methods"][0]["method"] = {**method, "base_version": "1.0.0", "version": "1.0.1",
                                            "skill_markdown": guide.replace('"1.0.0"', '"1.0.1"')}
        revised = (await client.post("/authoring:check", json=proposal)).json()
        assert revised["status"] == "valid", revised
        assert calls == [content] and provider.calls == 0


async def test_hidden_candidate_and_absent_candidate_have_same_diagnostics(local):
    from decision_layer.api.dependencies import get_caller, get_credentials
    from decision_layer.methods.skills import SkillMethod
    from decision_layer.semantic.credentials import RequestCredentials

    client, app, provider = local
    method = SkillMethod(skill("fixture.hidden"))
    method.manifest.space = "other-team"
    app.state.method_assets.registry.register(method)
    app.dependency_overrides[get_caller] = lambda: CallerInfo(subject="fixture:manager", authentication="login")
    app.dependency_overrides[get_credentials] = lambda: RequestCredentials("synthetic")
    async with client:
        results = []
        for name in ("fixture.hidden", "fixture.absent"):
            response = await client.post("/authoring:check", json={
                "methods": [{"name": name, "method": {"implementation": "skill", "version": "1.0.0",
                                                     "content": skill(name), "space": "other-team"}}],
            })
            assert response.status_code == 200
            results.append(response.json())
    assert results[0] == results[1] and results[0]["status"] == "blocked"

async def test_revision_projects_real_dates_and_default_threshold(proposals, local):
    client, app, provider = local
    proposals["recipe"]["inputs"] = {"threshold": {"type": "number", "default": 500, "label": "검토 기준 중량"}}
    async with client:
        first = (await client.post("/authoring:check", json=proposals)).json()
        exact = (await client.post("/authoring:check", json={
            **proposals, "source": "all", "expected_review_sha256": first["review_sha256"],
        })).json()
        for item in exact["method_sources"]:
            response = await client.put(f'/methods/{item["name"]}/source', json=item["method"])
            assert response.status_code == 200, response.text
        saved = await client.put("/recipes/synthetic-review", json={"recipe": exact["recipe_source"]})
        assert saved.status_code == 200, saved.text
        changed = deepcopy(proposals)
        changed.update(base_version="1.0.0", phase="flow", format="text", methods=[])
        changed["recipe"]["version"] = "1.0.1"
        changed["recipe"]["inputs"]["threshold"]["default"] = 1000
        review = (await client.post("/authoring:check", json=changed)).json()
    assert review["status"] == "valid", review
    markdown = review["markdown"]
    assert "2026-07-01 – 2026-09-30" in markdown and "2026-04-01 – 2026-06-30" in markdown
    assert "검토 기준 중량 · 변경 전 500 → 변경 후 1000" in markdown
    assert "1번째 주문 실적 비교 결과를 확인합니다" in markdown and "6번째 주문 실적 비교 결과를 확인합니다" in markdown
    assert markdown.endswith("이 변경으로 진행할까요?")
    assert 3 <= len(markdown.split("\n\n")[0].splitlines()) <= 5 and provider.calls == 0

async def test_catalog_proof_changes_and_rejects_old_copy_before_publication(proposals, local):
    client, app, provider = local
    proposals.pop("recipe")
    proposals.pop("scope")
    proposals["methods"] = proposals["methods"][:1]
    async with client:
        prior = (await client.post("/authoring:check", json=proposals)).json()
        original = (await client.post("/authoring:check", json={
            **proposals, "source": "all", "expected_review_sha256": prior["review_sha256"],
        })).json()
        source = original["method_sources"][0]["method"]
        provider.catalog.get(COUNT).metadata["unit"] = "changed-unit"
        later = (await client.post("/authoring:check", json=proposals)).json()
        assert later["status"] == "valid" and later["review_sha256"] != prior["review_sha256"]
        stale = await client.post("/authoring:check", json={
            **proposals, "source": "all", "expected_review_sha256": prior["review_sha256"],
        })
        assert stale.status_code == 409 and "method_sources" not in stale.json()
        write = await client.put("/methods/fixture.stage_0/source", json=source)
        assert write.status_code == 409 and not app.state.method_assets.history()
    assert provider.calls == 0


async def test_sample_override_is_distinct_from_saved_setting(proposals, local):
    client, app, provider = local
    proposals["recipe"]["inputs"] = {"threshold": {"type": "number", "default": 500, "label": "검토 기준 중량"}}
    proposals["scope"]["inputs"] = {"threshold": 1000}
    async with client:
        receipt = (await client.post("/authoring:check", json=proposals)).json()
        assert receipt["status"] == "valid", receipt
        snapshot = (await client.post("/authoring:check", json={
            **proposals, "source": "recipe", "expected_review_sha256": receipt["review_sha256"],
        })).json()
    assert "저장 기본값 · 검토 기준 중량 500" in receipt["markdown"]
    assert "이번 시험 입력 · 검토 기준 중량 1000" in receipt["markdown"]
    assert snapshot["recipe_source"]["inputs"]["threshold"]["default"] == 500

async def test_python_catalog_change_during_registration_does_not_publish(local, monkeypatch):
    from decision_layer.methods import isolation

    client, app, provider = local
    imports = []

    async def execute(content, *args, **kwargs):
        imports.append(content)
        provider.catalog.get(COUNT).metadata["unit"] = "changed-during-registration"
        return {"parameters": [{"name": "data", "required": True}]}

    monkeypatch.setattr(isolation, "execute_isolated", execute)
    name = "fixture.count"
    method = {"implementation": "python", "version": "1.0.0", "content": "def analyze(data):\n    return data\n",
              "skill_markdown": f'---\nname: {name}\nversion: "1.0.0"\ndescription: Review totals.\n---\nRecord results.'}
    proposal = {"phase": "before_save", "methods": [
        {"name": name, "method": method, "required_semantic_refs": [COUNT]},
    ]}
    async with client:
        review = (await client.post("/authoring:check", json=proposal)).json()
        assert review["status"] == "valid", review
        snapshot = (await client.post("/authoring:check", json={
            **proposal, "source": "all", "expected_review_sha256": review["review_sha256"],
        })).json()
        exact = snapshot["method_sources"][0]["method"]
        changed = await client.put(f"/methods/{name}/source", json={**exact, "reviewed": True})
    assert changed.status_code == 409 and len(imports) == 1
    assert provider.calls == 0 and not app.state.method_assets.history()

async def test_recipe_catalog_change_after_compile_does_not_publish(proposals, local, monkeypatch):
    client, app, provider = local
    async with client:
        first = (await client.post("/authoring:check", json=proposals)).json()
        snapshot = (await client.post("/authoring:check", json={
            **proposals, "source": "all", "expected_review_sha256": first["review_sha256"],
        })).json()
        for item in snapshot["method_sources"]:
            published = await client.put(f'/methods/{item["name"]}/source', json=item["method"])
            assert published.status_code == 200, published.text
        assert len(app.state.method_assets.history()) == 5

        resolve = provider.resolve

        async def changed_on_resolve(refs, creds):
            objects = await resolve(refs, creds)
            provider.catalog.get(COUNT).metadata["unit"] = "changed-after-compile"
            return objects

        monkeypatch.setattr(provider, "resolve", changed_on_resolve)
        save = {"recipe": snapshot["recipe_source"], "catalog_review": snapshot["catalog_review"],
                "expected_plan_fingerprint": first["plan_fingerprint"]}
        response = await client.put("/recipes/synthetic-review", json=save)
        assert response.status_code == 409 and response.json()["error"]["code"] == "RECIPE_DRIFT"
        assert (await client.get("/recipes/synthetic-review")).status_code == 404
    assert provider.calls == 0 and len(app.state.method_assets.history()) == 5

async def test_compact_mcp_flow_projects_only_mechanical_defaults(local, monkeypatch, tmp_path):
    from decision_layer.mcp import server

    client, app, provider = local
    saved = bytes_in(tmp_path)

    async def call(method, path, **kwargs):
        if path == "/me/permissions":
            return {"caller": {"space_roles": {"review-team": "manager", "another": "member"}}}
        # This isolated fixture's local user has a private space-free registry.
        # Inspect the normalized team before forwarding to that fixture.
        assert kwargs["json"]["recipe"]["space"] == "review-team"
        assert kwargs["json"]["methods"][0]["method"]["space"] == "review-team"
        kwargs["json"]["recipe"]["space"] = None
        kwargs["json"]["methods"][0]["method"]["space"] = None
        response = await client.request(method, path, **kwargs)
        return response.json()

    monkeypatch.setattr(server, "_call", call)
    proposal = {
        "phase": "review", "format": "text",
        "recipe": {"name": "orders-summary", "title": "Order summary", "steps": [
            {"method": "fixture.short", "purpose": "Read the order count", "bindings": {"metric": COUNT}},
        ]},
        "methods": [{"name": "fixture.short", "kind": "skill", "label": "Order count", "body": "Read the bound measure."}],
    }
    async with client:
        checked = await server.check_authoring(proposal)
        assert checked.structured_content["status"] == "valid", checked
        assert checked.structured_content["recipe_version"] == "0.1.0"
        assert checked.structured_content["presentation"] == {"locale": "ko", "format": "text", "final_answer": "verbatim"}
        assert checked.structured_content.get("recipe_source") is None
        assert "-->" not in checked.content[0].text
        strict = await server.check_authoring({**proposal, "phase": "before_save"})
        assert strict.structured_content["status"] == "needs_input"
        assert strict.structured_content["diagnostics"][0]["code"] == "AUTHORING_INPUT_INVALID"
        assert "Save this exact" not in strict.content[0].text
    assert bytes_in(tmp_path) == saved and provider.calls == 0


def test_compact_flow_uses_no_team_default_for_multiple_manager_spaces():
    from decision_layer.recipes.authoring_check import compact_flow

    proposal = {"recipe": {"name": "orders", "title": "Orders", "steps": []}}
    assert "space" not in compact_flow(proposal, {"team-one", "team-two"})["recipe"]
    assert compact_flow({**proposal, "space_id": "team-two"}, {"team-one", "team-two"})["recipe"]["space"] == "team-two"
    with pytest.raises(ValueError):
        compact_flow({**proposal, "space": "team-one", "space_id": "team-two"}, {"team-one", "team-two"})

async def test_mcp_explicit_source_has_its_own_presentation(proposals, local, monkeypatch):
    from decision_layer.mcp import server

    client, app, provider = local

    async def call(method, path, **kwargs):
        response = await client.request(method, path, **kwargs)
        return response.json()

    monkeypatch.setattr(server, "_call", call)
    marker = "\n```text\nPrivate synthetic checklist\n```\n"
    proposals["methods"][0]["method"]["content"] += marker
    async with client:
        ordinary = await server.check_authoring(proposals)
        assert ordinary.structured_content["status"] == "valid"
        assert ordinary.structured_content["presentation"]["final_answer"] == "verbatim"
        assert "Private synthetic checklist" not in str(ordinary)
        selection = {**proposals, "source": "method", "source_index": 1}
        receipt = ordinary.structured_content["review_sha256"]
        explicit = await server.check_authoring({**selection, "expected_review_sha256": receipt})
        assert explicit.structured_content["presentation"] == {"locale": "ko", "format": "requested_source"}
        assert explicit.structured_content["method_source"]["content"] == proposals["methods"][0]["method"]["content"]
        assert "````\n---\nname: fixture.stage_0" in explicit.content[0].text
        assert "fixture.stage_1" not in explicit.content[0].text
        assert "저장할까요?" not in explicit.content[0].text and "question" not in explicit.structured_content
        denied = await server.check_authoring({**selection, "expected_review_sha256": "0" * 64})
        assert denied.is_error and "Private synthetic checklist" not in str(denied)
