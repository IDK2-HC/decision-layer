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
from tests.support.semantic import COUNT, DT, Q3, FakeProvider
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
                        assert len((await session.list_tools()).tools) == 20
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
                    assert len((await session.list_tools()).tools) == 20
                    return await _analysis(session)

        http_run = asyncio.run(via_http())
        stdio_run = asyncio.run(via_stdio())
        assert http_run["run_id"] != stdio_run["run_id"]
        assert provider.calls == 2
