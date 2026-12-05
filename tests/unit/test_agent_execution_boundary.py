from fastapi.testclient import TestClient

import pytest

from decision_layer.api.app import create_app
from decision_layer.settings import Settings
from tests.support.semantic import FakeProvider, Q3


@pytest.mark.usefixtures("query_methods")
def test_web_loads_metadata_and_saves_a_plan_but_cannot_dispatch_analysis(monkeypatch, tmp_path, cube_meta):
    from decision_layer import console

    provider = FakeProvider(cube_meta)
    monkeypatch.setattr(console, "create_app", lambda settings: create_app(settings, provider))
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    settings = Settings(
        database_url="memory", allow_service_credentials=True,
        cube_api_secret="test-secret-at-least-32-characters", recipes_dir=str(tmp_path / "recipes"),
    )
    app = console.create_console(settings, static)
    authored = {
        "name": "compiler-only", "version": "1.0.0", "title": "A recipe",
        "description": "Check semantic metadata", "authoring": "natural", "mode": "pipeline",
        "steps": [{"id": "first", "method": "test.series", "purpose": "평가 기간 @ecom_order.return_rate 추이를 비교한다.",
                   "params": {"granularity": "month"}}],
    }
    paths = [
        ("POST", "/runs"), ("POST", "/analyses:blocked"), ("POST", "/runs/example:use-recipe"),
        ("POST", "/recipes:preview"), ("POST", "/methods/test.series:run"),
        ("PUT", "/runs/example/scope"), ("POST", "/runs/example/steps"),
        ("POST", "/runs/example/steps/step/queries"), ("POST", "/runs/example/steps/step:finish"),
        ("POST", "/runs/example:complete"), ("POST", "/runs/example/remediations/item:retry"),
    ]
    with TestClient(app) as client:
        assert client.get("/api/semantic/catalog").status_code == 200
        compiled = client.post("/api/recipes:compile", json={"recipe": authored})
        assert compiled.json()["status"] == "valid", compiled.json()
        saved = client.put("/api/recipes/compiler-only", json={"recipe": authored})
        assert saved.status_code == 200, saved.json()
        payload = {"recipe": saved.json(), "step_index": 0, "scope": {"date_range": Q3}}
        for prefix in ("", "/api"):
            for verb, path in paths:
                response = client.request(verb, prefix + path, json=payload,
                                          headers={"X-Decision-Layer-Client": "mcp", "Origin": "http://testserver"})
                assert response.status_code == 403, (verb, path, response.text)
                assert response.json()["error"]["code"] == "AGENT_EXECUTION_REQUIRED"
            assert client.post(prefix + "/recipes:confirm-preview", json=payload).status_code == 404
            assert client.get(prefix + "/runs").json() == []
        assert provider.calls == 0
