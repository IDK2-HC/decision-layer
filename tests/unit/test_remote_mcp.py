"""Remote MCP over streamable HTTP in shared deployments (ADR-130)."""
import asyncio
import json
import socket
import sys
from contextlib import contextmanager
from pathlib import Path
import threading
import time

import httpx
import pytest

import httpx2
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client

from decision_layer import console
from decision_layer.api.app import create_app
from decision_layer.login.sessions import Person
from decision_layer.settings import Settings
from tests.support.semantic import CHANNEL, COUNT, DT, Q2, Q3, FakeProvider
from tests.unit.test_shared_login import shared_settings


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def running(settings, static):
    import uvicorn

    port = _free_port()
    app = console.create_console(settings, static_dir=static)
    api = next(route.app for route in app.routes if getattr(route, "path", None) == "/api")
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    instance = uvicorn.Server(config)
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if instance.started:
                break
            time.sleep(0.05)
        assert instance.started, "Local regression server did not start"
        yield f"http://127.0.0.1:{port}", api
    finally:
        instance.should_exit = True
        thread.join(timeout=10)


@pytest.fixture
def runtime(monkeypatch, tmp_path, cube_meta):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    provider = FakeProvider(cube_meta)
    monkeypatch.setattr(console, "create_app", lambda settings: create_app(settings, provider))
    return static, provider


@pytest.fixture
def server(tmp_path, runtime):
    static, _ = runtime
    with running(shared_settings(tmp_path / "recipes"), static) as (url, api):
        yield url, api.state.login


async def _analysis(session):
    expected = {
        "question": "How many orders were recorded?",
        "goals": [{"id": "orders", "description": "Count orders", "semantic_refs": [COUNT]}],
        "date_range": list(Q3),
        "time_dimension": DT,
    }
    started = await session.call_tool("start_analysis", expected)
    assert not started.is_error, started
    run = started.structured_content or json.loads(started.content[0].text)
    assert run and run.get("run_id"), started
    ran = await session.call_tool("run_step", {
        "run_id": run["run_id"], "method": "test.lookup", "purpose": "Read the period order count",
        "goal_ids": ["orders"], "bindings": {"metric": COUNT},
    })
    assert not ran.is_error, ran
    outcome = ran.structured_content or json.loads(ran.content[0].text)
    assert outcome and outcome.get("status") == "success", ran
    return run



def test_mcp_requires_an_access_token(server):
    url, _login = server
    for headers in ({}, {"Authorization": "Bearer some-cube-jwt"}):
        response = httpx.post(url + "/mcp", headers=headers, json={})
        assert response.status_code == 401 and response.headers["www-authenticate"].startswith("Bearer")


@pytest.mark.usefixtures("query_methods")
@pytest.mark.parametrize("oauth", [False, True])
def test_mcp_tools_run_as_the_token_owner(server, runtime, oauth):

    url, login = server
    options = {"seconds": 3600, "client_id": "test-client", "resource": login.config.public_url + "/mcp"} if oauth else {}
    token, _record = asyncio.run(login.tokens.create(Person("oidc:alice", "user", "Alice"), "test", 1, **options))

    async def call(headers):
        async with httpx2.AsyncClient(headers=headers, timeout=30) as http, \
                streamable_http_client(url + "/mcp", http_client=http) as (read, write), \
                ClientSession(read, write) as session:
            await session.initialize()
            tools = {tool.name for tool in (await session.list_tools()).tools}
            result = await session.call_tool("list_methods", {})
            return tools, result, await _analysis(session)

    headers = {"Authorization": f"Bearer {token}"}
    tools, result, run = asyncio.run(call(headers))
    assert {"list_methods", "start_analysis", "get_run"} <= tools
    assert not result.is_error and "methods" in str(result.structured_content or result.content)
    assert run["owner"] == "oidc:alice"
    evidence = httpx.get(url + f"/api/runs/{run['run_id']}", headers=headers).json()
    assert evidence["origin"] == "mcp" and evidence["steps"][0]["result"]["provenance"]["queries"]
    calls = runtime[1].calls
    assert calls == 1
    for prefix in ("", "/api"):
        response = httpx.post(url + prefix + "/runs", headers={**headers, "X-Decision-Layer-Client":"mcp"}, json={})
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "AGENT_EXECUTION_REQUIRED"
    assert runtime[1].calls == calls
    asyncio.run(login.tokens.revoke("oidc:alice", _record.id))
    # Invalid tokens are now rejected before MCP initialization/listing, not only
    # when a tool forwards the token to the API.
    revoked = httpx.post(url + "/mcp", headers={"Authorization": f"Bearer {token}"}, json={})
    assert revoked.status_code == 401


def test_mcp_rejects_wrong_resource_and_expired_tokens(server):
    url, login = server
    for resource, seconds in (("https://cube.example/mcp", 3600), (login.config.public_url + "/mcp", -1)):
        token, record = asyncio.run(login.tokens.create(Person("oidc:alice", "admin"), "test", 0,
            seconds=seconds, client_id="test-client", resource=resource))
        response = httpx.post(url + "/mcp", headers={"Authorization": "Bearer " + token}, json={})
        assert response.status_code == 401


def _trial_draft(name="trial-count", method="test.lookup"):
    return {
        "name": name, "version": "1.0.0", "title": "Count orders", "description": "Count recorded orders",
        "mode": "pipeline", "steps": [
            {"id": "count", "method": method, "purpose": "Read @ecom_order.count"},
        ],
    }


async def _trial_tool(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result
    return result.structured_content or json.loads(result.content[0].text)


async def test_draft_trial_passes_declared_table_and_matches_saved_pipeline(
    tmp_path, runtime, query_methods, isolated_plain,
):
    from decision_layer.core.models import DataInput, ResultPort, RoleSpec
    from decision_layer.methods.plain import ResultLayout
    from tests.support.plain import make_method
    from tests.support.semantic import AMOUNT, CAT, SELLER
    from tests.unit.test_mixed_handoffs import DRIVERS_SOURCE, PairReview

    producer = make_method(
        "test.trial_drivers", DRIVERS_SOURCE,
        inputs={"data": DataInput(columns={
            "amount": RoleSpec(kind="measure"), "product": RoleSpec(kind="dimension"),
            "customer": RoleSpec(kind="dimension"),
        })},
        layout=ResultLayout(title="Customer drivers", keys={"product": "product", "customer": "customer"}),
    )
    producer.manifest.result_ports["drivers"] = ResultPort(path="primary.data", label="Customer drivers", type="table")
    consumer = PairReview()
    query_methods.register(producer)
    query_methods.register(consumer)
    draft = {
        "name": "trial-pairs", "version": "1.0.0", "title": "Customer drivers",
        "description": "Review product and customer pairs", "mode": "pipeline",
        "steps": [
            {"id": "drivers", "method": producer.manifest.name,
             "purpose": "List customers for each product by order amount.",
             "bindings": {"amount": AMOUNT, "product": CAT, "customer": SELLER}},
            {"id": "review", "method": consumer.manifest.name,
             "purpose": "Review the product and customer pairs from [[step:drivers]]."},
        ],
    }
    scope = {"date_range": list(Q3), "time_dimension": DT}
    static, provider = runtime
    with running(shared_settings(tmp_path / "recipes"), static) as (url, api):
        token, _ = await api.state.login.tokens.create(Person("oidc:reviewer", "admin"), "test", 1)
        headers = {"Authorization": f"Bearer {token}"}
        async with (
            httpx.AsyncClient(base_url=url, headers=headers) as web,
            httpx2.AsyncClient(headers=headers, timeout=30) as http,
            streamable_http_client(url + "/mcp", http_client=http) as (read, write),
            ClientSession(read, write) as client,
        ):
            await client.initialize()
            compiled = (await web.post("/api/recipes:compile", json={"recipe": draft})).json()
            assert compiled["status"] == "valid", compiled
            assert compiled["plan"]["handoffs"] == [{
                "from_step_id": "drivers", "to_step_id": "review", "output": "Customer drivers",
                "target_input": "targets", "member": None, "kind": "port",
            }]
            assert "targets" not in compiled["recipe"]["steps"][1]["params"]
            assert provider.calls == 0

            result = await _trial_tool(client, "preview_recipe", draft=draft, scope=scope)
            assert result["draft_trial"] and result["status"] == "completed", result.get("error")
            trial = await _trial_tool(client, "get_run", run_id=result["run_id"])
            assert len(trial["steps"]) == 2 and trial["verified_checks"] and not trial["unverified_or_missing"]
            assert "presentation" not in trial
            producer_step, consumer_step = trial["steps"]
            rows = producer_step["result"]["primary"]["data"]
            assert rows
            assert consumer_step["params"]["targets"] == rows
            assert consumer_step["result"]["primary"]["data"] == rows
            assert consumer_step["input_resolutions"] == [{
                "field": "params.targets", "source": {"source": "step", "step_id": "drivers", "output": "primary.data"},
                "resolved": rows,
            }]
            assert provider.calls == 1 and len((await web.get("/api/runs")).json()) == 1
            assert (await web.get("/api/recipes")).json() == []

            receipt = {"run_id": trial["run_id"], "scope": trial["scope"]}
            saved = await _trial_tool(client, "save_recipe", recipe=draft, trial=receipt,
                                      required_semantic_refs=[AMOUNT, CAT, SELLER])
            assert saved["status"] == "published"
            history = (await web.get(f"/api/recipes/{saved['name']}/history")).json()
            assert len(history) == 1 and history[0]["trial_run_id"] == trial["run_id"]
            assert provider.calls == 1 and len((await web.get("/api/runs")).json()) == 1

            started = await _trial_tool(
                client, "start_analysis", question="Which product and customer pairs should we review?",
                recipe=f"{saved['name']}@{saved['version']}", **scope,
                goals=[{"id": "pairs", "description": "Review product and customer pairs", "semantic_refs": [AMOUNT]}],
                recipe_selection={"reason": "The procedure compares these product and customer pairs.", "goal_ids": ["pairs"]},
            )
            assert not started["preview"] and started["recipe_invocation"]["completed"], started
            saved_run = await _trial_tool(client, "get_run", run_id=started["run_id"])
            named = await _trial_tool(client, "preview_recipe", name=saved["name"], version=saved["version"], scope=scope)
            assert named["preview"] and not named["draft_trial"] and named["status"] == "completed"
            for run in (saved_run, named):
                assert [item["result"]["status"] for item in run["steps"]] == ["success", "success"]
                for actual, expected in zip(run["steps"], trial["steps"], strict=True):
                    assert actual["result"]["primary"] == expected["result"]["primary"]
                    assert actual["input_resolutions"] == expected["input_resolutions"]
                assert run["verified_checks"] == trial["verified_checks"] and not run["unverified_or_missing"]
            assert provider.calls == 3 and len((await web.get("/api/runs")).json()) == 3


@pytest.mark.usefixtures("query_methods")
@pytest.mark.parametrize(("locale", "question", "note"), [
    ("en", "Would you like to save this analysis, or change the conditions and test it again?",
     "In the same reply, show the result table, then ask this question as the last line. Call save_recipe only after the user explicitly chooses to save."),
    ("ko", "이 분석을 저장할까요, 아니면 조건을 바꿔 다시 시험할까요?",
     "같은 답변에서 결과표를 보여 주고 마지막 줄에 이 질문을 하세요. 사용자가 명시적으로 저장을 선택한 후에만 save_recipe를 호출하세요."),
], ids=["en", "ko"])
async def test_authenticated_draft_trial_links_exact_first_save_without_another_run(
    server, runtime, monkeypatch, locale, question, note,
):
    url, login = server
    token, _ = await login.tokens.create(Person("oidc:editor", "admin"), "test", 1)
    other_token, _ = await login.tokens.create(Person("oidc:reviewer", "admin"), "test", 1)
    headers = {"Authorization": f"Bearer {token}", "Accept-Language": locale}
    draft = _trial_draft()
    draft["steps"].append({"id": "check", "method": "test.lookup", "purpose": "Check @ecom_order.count"})
    draft["compiled_plan"] = {"fingerprint": "from-client", "methods": {}, "semantic_members": {}}
    draft["validators"] = [{"name": "complete_period"}]
    draft["inputs"] = {"label": {"type": "string", "default": "orders"}}
    scope = {"date_range": list(Q3), "filters": [{"member": CHANNEL, "operator": "equals", "values": ["app"]}]}
    provider = runtime[1]
    async with (
        httpx.AsyncClient(base_url=url, headers=headers) as web,
        httpx2.AsyncClient(headers=headers, timeout=30) as http,
        streamable_http_client(url + "/mcp", http_client=http) as (read, write),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        denied = await web.post("/api/recipes:preview", headers={"X-Decision-Layer-Client": "mcp"},
                                json={"recipe": draft, "scope": scope, "step_index": 1, "draft_trial": True})
        assert denied.status_code == 403 and denied.json()["error"]["code"] == "AGENT_EXECUTION_REQUIRED"
        blocked = _trial_draft("blocked-trial")
        blocked["steps"][0]["purpose"] = "Read @ecom_order.unavailable"
        for bad in (
            {"draft": draft},
            {"draft": draft, "name": draft["name"], "scope": scope},
            {"name": draft["name"], "scope": scope},
            {"draft": draft, "scope": {"date_range": ["2023-01-01", "2026-12-31"]}},
            {"draft": draft, "scope": {**scope, "inputs": {"unknown": True}}},
            {"draft": draft, "scope": {**scope, "time_dimension": COUNT}},
        ):
            assert "error" in await _trial_tool(client, "preview_recipe", **bad)
        result = await _trial_tool(client, "preview_recipe", draft=blocked, scope=scope)
        assert result["status"] == "blocked" and result["diagnostics"]
        assert (await web.get("/api/runs")).json() == []
        assert (await web.get("/api/recipes")).json() == []
        assert provider.calls == 0

        if locale == "ko":
            from decision_layer.mcp import server as mcp_server

            release_query = threading.Event()
            execute = provider.execute

            async def wait_for_preview_response(*args, **kwargs):
                assert await asyncio.to_thread(release_query.wait, 10)
                return await execute(*args, **kwargs)

            with monkeypatch.context() as background:
                background.setattr(mcp_server, "WAIT_SECONDS", 0)
                background.setattr(provider, "execute", wait_for_preview_response)
                try:
                    pending = await _trial_tool(client, "preview_recipe", draft=draft, scope=scope)
                    assert pending["draft_trial"] and pending["status"] == "running"
                    assert "get_run" in pending["next"] and question not in pending["next"]
                finally:
                    release_query.set()
            checked = await _trial_tool(client, "get_run", run_id=pending["run_id"], wait=True)
        else:
            checked = await _trial_tool(client, "preview_recipe", draft=draft, scope=scope)
        assert checked["preview"] and checked["draft_trial"] and checked["status"] == "completed", checked
        assert [step["id"] for step in checked["steps"]] == ["count", "check"]
        assert all(step["result"]["primary"]["type"] == "table" for step in checked["steps"])
        assert checked["verified_checks"] and not checked["unverified_or_missing"]
        assert checked["next"] == {"question": question, "note": note}
        recorded = await _trial_tool(client, "get_run", run_id=checked["run_id"], wait=True)
        assert recorded["next"] == checked["next"]
        trial = {"run_id": recorded["run_id"], "scope": recorded["scope"]}
        evidence = (await web.get(f"/api/runs/{trial['run_id']}")).json()
        assert evidence["recipe_snapshot"]["status"] == "draft"
        assert evidence["recipe_snapshot"]["compiled_plan"]["fingerprint"] != "from-client"
        assert (await web.get("/api/recipes")).json() == []
        assert provider.calls == 2 and len((await web.get("/api/runs")).json()) == 1

        wrong_dates = {key: value for key, value in trial["scope"].items() if key != "period"} | {"date_range": list(Q2)}
        for changed, proof in (
            (draft, {**trial, "scope": wrong_dates}),
            (draft, {**trial, "scope": {**trial["scope"], "filters": []}}),
            (draft, {**trial, "scope": {**trial["scope"], "inputs": {"label": "other"}}}),
            ({**draft, "title": "Changed trial"}, trial),
        ):
            denied = await _trial_tool(client, "save_recipe", recipe=changed, trial=proof)
            assert denied["error"]["details"]["field"] == "trial", denied
        foreign = await web.put(f"/api/recipes/{draft['name']}", headers={"Authorization": f"Bearer {other_token}"},
                                json={"recipe": draft, "trial": trial})
        assert foreign.status_code == 422 and foreign.json()["error"]["details"]["field"] == "trial"
        with monkeypatch.context() as changed_catalog:
            changed_catalog.setitem(provider.catalog.get(COUNT).metadata, "unit", "changed unit")
            denied = await _trial_tool(client, "save_recipe", recipe=draft, trial=trial)
            assert denied["error"]["details"]["field"] == "trial", denied
        assert (await web.get("/api/recipes")).json() == [] and provider.calls == 2

        saved = await _trial_tool(client, "save_recipe", recipe=draft, trial=trial, required_semantic_refs=[COUNT])
        assert saved["status"] == "published" and saved["origin_runs"] == []
        events = (await web.get(f"/api/recipes/{draft['name']}/history")).json()
        assert len(events) == 1 and events[0]["trial_run_id"] == trial["run_id"] and events[0]["source_run"] is None
        assert provider.calls == 2 and len((await web.get("/api/runs")).json()) == 1
        replay = await _trial_tool(client, "save_recipe", recipe=draft, base_version=saved["version"], trial=trial)
        assert replay["error"]["details"]["field"] == "trial"

        versioned = await _trial_tool(client, "preview_recipe", name=saved["name"], version=saved["version"], scope=scope)
        assert versioned["preview"] and not versioned["draft_trial"]
        assert "question" not in versioned.get("next", {})
        bad_evidence = {"run_id": versioned["run_id"], "scope": versioned["scope"]}
        denied = await _trial_tool(client, "save_recipe", recipe=_trial_draft("different-recipe"), trial=bad_evidence)
        assert denied["error"]["details"]["field"] == "trial"
        assert len((await web.get("/api/recipes")).json()) == 1 and provider.calls == 4


@pytest.mark.usefixtures("query_methods")
@pytest.mark.parametrize("corruption", ["fingerprint", "invalid_scope", "unconfirmed_scope", "space"])
async def test_corrupt_draft_trial_evidence_cannot_offer_save(server, runtime, monkeypatch, corruption):
    from decision_layer.runs.store import MemoryRunStore

    url, login = server
    token, _ = await login.tokens.create(Person("oidc:editor", "admin"), "test", 1)
    headers = {"Authorization": f"Bearer {token}", "Accept-Language": "en"}
    draft = _trial_draft()
    async with (
        httpx.AsyncClient(base_url=url, headers=headers) as web,
        httpx2.AsyncClient(headers=headers, timeout=30) as http,
        streamable_http_client(url + "/mcp", http_client=http) as (read, write),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        trial = await _trial_tool(client, "preview_recipe", draft=draft, scope={"date_range": list(Q3)})
        assert trial["status"] == "completed" and trial["next"]["question"]
        original_get = MemoryRunStore.get

        async def get_with_corruption(store, run_id):
            run = await original_get(store, run_id)
            if run.id == trial["run_id"]:
                if corruption == "fingerprint":
                    run.recipe_snapshot.compiled_plan.fingerprint = "corrupt"
                elif corruption == "invalid_scope":
                    run.plan.scope["inputs"] = "malformed"
                elif corruption == "unconfirmed_scope":
                    run.plan.scope = {"period": {"mode": "all"}}
                elif corruption == "space":
                    run.space = "different-space"
            return run

        monkeypatch.setattr(MemoryRunStore, "get", get_with_corruption)
        saved = await _trial_tool(client, "save_recipe", recipe=draft,
                                  trial={"run_id": trial["run_id"], "scope": trial["scope"]})
        assert saved["error"]["details"]["field"] == "trial"
        reason = "confirmed scope" if corruption.endswith("_scope") else "definitions changed"
        assert reason in saved["error"]["message"]
        recorded = await _trial_tool(client, "get_run", run_id=trial["run_id"], wait=True)
        assert recorded["status"] == "completed" and recorded["steps"][0]["result"]["primary"]["data"]
        assert "question" not in recorded.get("next", {})
        assert (await web.get("/api/recipes")).json() == []
        assert len((await web.get("/api/runs")).json()) == 1 and runtime[1].calls == 1


@pytest.mark.usefixtures("query_methods")
async def test_draft_skill_wait_and_failure_cannot_be_saved(server, runtime):
    url, login = server
    token, _ = await login.tokens.create(Person("oidc:editor", "admin"), "test", 1)
    headers = {"Authorization": f"Bearer {token}"}
    draft = _trial_draft(method="analysis.metric_lookup")
    async with (
        httpx2.AsyncClient(headers=headers, timeout=30) as http,
        streamable_http_client(url + "/mcp", http_client=http) as (read, write),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        waiting = await _trial_tool(client, "preview_recipe", draft=draft, scope={"date_range": list(Q3)})
        assert waiting["draft_trial"] and waiting["status"] == "open" and waiting["active_skill_step"] == "count", waiting
        assert waiting["next"]["tools"] == ["run_skill_query", "finish_skill_step"]
        assert "question" not in waiting["next"]
        trial = {"run_id": waiting["run_id"], "scope": waiting["scope"]}
        assert (await _trial_tool(client, "save_recipe", recipe=draft, trial=trial))["error"]["details"]["field"] == "trial"
        failed = await _trial_tool(client, "finish_skill_step", run_id=waiting["run_id"], step_id="count",
                                   reason="The requested calculation could not be applied.", status="refused")
        assert failed["draft_trial"] and failed["status"] == "failed"
        assert failed["steps"][0]["result"]["status"] == "refused"
        assert "question" not in failed.get("next", {})
        assert (await _trial_tool(client, "save_recipe", recipe=draft, trial=trial))["error"]["details"]["field"] == "trial"
        assert runtime[1].calls == 0

        retry = await _trial_tool(client, "preview_recipe", draft=draft, scope={"date_range": list(Q3)})
        observed = await _trial_tool(client, "run_skill_query", run_id=retry["run_id"], step_id="count",
                                     query_id="count_orders", purpose="Count orders in the confirmed period",
                                     spec={"grain": "aggregate", "measures": [COUNT], "limit_rows": 10,
                                           "time": {"dimension": DT, "date_range": list(Q3)}})
        assert observed["status"] == "success", observed
        complete = await _trial_tool(client, "finish_skill_step", run_id=retry["run_id"], step_id="count",
                                     reason="Recorded the confirmed period's order count.")
        assert complete["status"] == "completed" and not complete["unverified_or_missing"], complete
        assert complete["verified_checks"] and complete["steps"][0]["result"]["primary"]["data"]
        assert complete["next"]["question"]
        assert "save_recipe" in complete["next"]["note"]
        saved = await _trial_tool(client, "save_recipe", recipe=draft,
                                  trial={"run_id": complete["run_id"], "scope": complete["scope"]})
        assert saved["status"] == "published" and runtime[1].calls == 1


@pytest.mark.usefixtures("query_methods")
async def test_draft_trial_requires_editor_permission(server, runtime):
    from decision_layer.spaces.models import Space

    url, login = server
    space = Space(id="sales", name="Sales", revision=1, updated_at="2026-01-01", updated_by="test",
                  bindings=[{"group": "sales", "role": "member"}, {"group": "sales-editor", "role": "manager"}])
    await login.spaces.save(space, 0, {})
    token, _ = await login.tokens.create(Person("oidc:guest", "user", groups=("sales",)), "test", 1)
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as http,
        streamable_http_client(url + "/mcp", http_client=http) as (read, write),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        denied = await _trial_tool(client, "preview_recipe", draft=_trial_draft(), scope={"date_range": list(Q3)})
        assert denied["error"]["code"] == "RECIPE_PERMISSION_REQUIRED"
        denied = await _trial_tool(client, "preview_recipe", draft={**_trial_draft(), "space": space.id},
                                   scope={"date_range": list(Q3)})
        assert denied["error"]["code"] == "SPACE_ACCESS_DENIED"
        assert runtime[1].calls == 0


@pytest.mark.usefixtures("query_methods")
@pytest.mark.parametrize("warning", [False, True], ids=["partial", "warning"])
async def test_draft_trial_requires_all_steps_and_checks(server, runtime, monkeypatch, warning):
    from decision_layer.methods import InvalidBinding

    url, login = server
    token, _ = await login.tokens.create(Person("oidc:editor", "admin"), "test", 1)
    draft = _trial_draft()
    provider = runtime[1]
    if warning:
        draft["validators"] = [{"name": "unavailable-check"}]
    else:
        draft["steps"] += [{"id": "check", "method": "test.lookup", "purpose": "Check @ecom_order.count"}]
        execute = provider.execute

        async def fail_second(*args, **kwargs):
            if provider.calls == 1:
                raise InvalidBinding("Synthetic failure at the second step")
            return await execute(*args, **kwargs)

        monkeypatch.setattr(provider, "execute", fail_second)
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as http,
        streamable_http_client(url + "/mcp", http_client=http) as (read, write),
        ClientSession(read, write) as client,
    ):
        await client.initialize()
        trial = await _trial_tool(client, "preview_recipe", draft=draft, scope={"date_range": list(Q3)})
        assert trial["draft_trial"] and trial["steps"][0]["result"]["status"] == "success", trial
        assert trial["unverified_or_missing"]
        assert "question" not in trial.get("next", {})
        if not warning:
            assert trial["status"] == "failed" and trial["error"]["message"] == "Synthetic failure at the second step"
            assert len(trial["steps"]) == 1
            assert any(check["step_id"] == "check" for check in trial["unverified_or_missing"])
        proof = {"run_id": trial["run_id"], "scope": trial["scope"]}
        denied = await _trial_tool(client, "save_recipe", recipe=draft, trial=proof)
        assert denied["error"]["details"]["field"] == "trial" and provider.calls == 1


@pytest.mark.parametrize('header,expected', [(None, 'ko'), ('en', 'en'), ('ko-KR', 'ko')])
async def test_remote_mcp_forwards_request_or_deployment_language_and_restores_context(header, expected):
    from types import SimpleNamespace
    from decision_layer.i18n import get_locale
    from decision_layer.mcp.remote import _RequireAccessToken
    from decision_layer.mcp.server import REQUEST_API, REQUEST_LOCALE, REQUEST_TOKEN, _client

    seen = []
    class Tokens:
        async def verify(self, token, **kwargs):
            return SimpleNamespace(person=lambda: Person("oidc:test", "user"))
    async def downstream(scope, receive, send):
        async with _client() as client:
            seen.append((client.headers['Accept-Language'], get_locale()))
    from unittest.mock import AsyncMock
    login = SimpleNamespace(refresh=AsyncMock(), tokens=Tokens(), config=SimpleNamespace(public_url='https://dl.example'),
                            settings=SimpleNamespace(locale='ko', http_allowed_hosts=('dl.example',)))
    from decision_layer.login.tokens import PREFIX
    headers = [(b'authorization', ('Bearer ' + PREFIX + 'test').encode())]
    if header:
        headers.append((b'accept-language', header.encode()))
    previous = get_locale()
    await _RequireAccessToken(downstream, login.settings, downstream, login)(
        {'type': 'http', 'headers': headers}, None, None
    )
    assert seen == [(expected, expected)]
    assert REQUEST_LOCALE.get() is None and REQUEST_TOKEN.get() is None and REQUEST_API.get() is None
    assert get_locale() == previous


@pytest.mark.usefixtures("query_methods")
def test_local_mcp_authenticated_http_and_packaged_stdio_execute(tmp_path, runtime):
    static, provider = runtime
    token = "local-synthetic-token-" + "a" * 32
    token_path = tmp_path / "mcp-token"
    token_path.write_text(token)
    token_path.chmod(0o600)
    settings = Settings(
        database_url="memory", deployment_mode="demo", allow_service_credentials=True,
        cube_api_secret="test-secret-at-least-32-characters", recipes_dir=str(tmp_path / "recipes"),
        local_mcp_token_file=str(token_path), http_allowed_hosts=("127.0.0.1", "localhost"),
    )
    with running(settings, static) as (url, _):
        endpoint = url + "/mcp"
        headers = {"Authorization": f"Bearer {token}"}
        assert httpx.post(endpoint, json={}).status_code == 401
        assert httpx.post(endpoint, headers={**headers, "Origin": "https://web.example"}, json={}).status_code == 403
        assert httpx.post(url + "/api/runs", headers=headers, json={}).status_code == 403
        assert httpx.get(url + "/api/runs").json() == []
        assert provider.calls == 0

        async def via_http():
            async with httpx2.AsyncClient(headers=headers, trust_env=False) as http:
                async with streamable_http_client(endpoint, http_client=http) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                        assert "check_authoring" in tools and tools["check_authoring"].annotations.read_only_hint
                        check = await session.call_tool("check_authoring", {"proposal": {"recipe": {
                            "name": "synthetic-preflight", "version": "0.1.0", "title": "Weekly orders",
                            "description": "Read orders", "mode": "pipeline",
                            "steps": [{"method": "test.lookup", "purpose": "Read @ecom_order.count",
                                       "bindings": {"metric": COUNT}}],
                        }}})
                        assert not check.is_error and len(check.content) == 1
                        assert check.content[0].text.startswith("```mermaid" if check.structured_content["status"] == "valid" else "1.")
                        assert provider.calls == 0
                        assert "cube://" not in str(check.structured_content)
                        return await _analysis(session)

        async def via_stdio():
            params = StdioServerParameters(
                command=sys.executable, args=["-m", "decision_layer.mcp.server"],
                env={"DL_API_URL": url, "DL_LOCAL_MCP_TOKEN_FILE": str(token_path),
                     "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")},
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                    assert "check_authoring" in tools and tools["check_authoring"].annotations.read_only_hint
                    return await _analysis(session)

        http_run = asyncio.run(via_http())
        stdio_run = asyncio.run(via_stdio())
        assert http_run["run_id"] != stdio_run["run_id"]
        assert provider.calls == 2
