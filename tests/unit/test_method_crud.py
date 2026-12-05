import asyncio
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from decision_layer.api.app import create_app
from decision_layer.methods import assets, isolation
from decision_layer.methods.assets import AssetConflict, MethodAssets, MethodWriteRequest
from decision_layer.methods.registry import MethodRegistry
from decision_layer.methods.templates import plain_guide
from tests.unit.test_method_asset_editor import app
from tests.unit.test_shared_login import FakeIdP, shared_settings, sign_in


NAME = "workshop.weekly_change"
SOURCE = f"/methods/{NAME}/source"


def skill(version, text):
    content = f"---\nname: {NAME}\nversion: {version}\ndescription: Compare weekly sales\n---\n\n{text}\n"
    return {"implementation": "skill", "version": version, "content": content}


def test_versioned_skill_create_update_and_archive_preserve_source_after_restart(tmp_path, provider):
    original = skill("1.0.0", "Compare closed weeks.")
    changed = skill("1.0.1", "Compare sales over two closed weeks.")
    with TestClient(app(tmp_path, provider)) as client:
        assert client.get("/methods:capabilities").json() == {"create": True}
        first = client.put(SOURCE, json=original)
        assert first.status_code == 200, first.text
        assert first.json()["version"] == "1.0.0"
        assert client.put(SOURCE, json=changed).status_code == 409
        assert client.put(SOURCE, json={**changed, "base_version": "1.0.0", "note": "Explain scope"}).status_code == 200
        assert client.get(SOURCE).json()["permissions"]["archive"]
        assert client.get(SOURCE).json()["content"] == changed["content"]
        historic = client.get(SOURCE, params={"version": "1.0.0"}).json()
        assert historic["content"] == original["content"] and not historic["permissions"]["write"]
        assert client.delete(f"/methods/{NAME}", params={"base_version": "1.0.0"}).status_code == 409
        archived = client.delete(f"/methods/{NAME}", params={"base_version": "1.0.1"})
        assert archived.status_code == 204, archived.text
        assert all(method["name"] != NAME for method in client.get("/methods").json())
        assert client.get(SOURCE).status_code >= 400
        assert client.put(SOURCE, json=original).status_code == 409
        assert client.delete("/methods/analysis.drilldown", params={"base_version": "2.2.0"}).status_code == 400

    with TestClient(app(tmp_path, provider)) as client:
        assert client.get(SOURCE).status_code >= 400
        history = client.get(SOURCE, params={"version": "1.0.1"}).json()
        assert history["content"] == changed["content"]
        assert [v["version"] for v in history["history"]] == ["1.0.0", "1.0.1"]
        assert client.get(f"/methods/{NAME}/guide", params={"version": "1.0.0"}).status_code == 200


@pytest.mark.parametrize(("implementation", "authoring", "can_write"),
                         [("skill", None, True), ("python", "plain", True), ("python", None, False)])
def test_source_handoff_access_for_legacy_drafts(tmp_path, provider, implementation, authoring, can_write):
    with TestClient(app(tmp_path, provider)) as client:
        draft = client.post("/methods", json={"name": NAME, "implementation": implementation, "authoring": authoring,
                                              "label": "Compare", "description": "Compare closed weeks."})
        assert draft.status_code == 201, draft.text
        source = client.get(SOURCE).json()
        assert source["version"] is None and source["draft"]["revision"] == draft.json()["revision"]
        assert source["permissions"]["write"] is can_write


def test_python_source_write_checks_exact_reviewed_source_and_preserves_compatibility_draft(tmp_path, provider, monkeypatch):
    checked = []

    async def worker(source, tables, options, *, check, timeout):
        checked.append(source)
        assert tables == options == {} and check
        return {"parameters": [{"name": "data", "required": True}]}

    def refuse_import(*args):
        pytest.fail("Plain Python must not be imported by the API.")

    monkeypatch.setattr(isolation, "execute_isolated", worker)
    monkeypatch.setattr(assets, "import_method", refuse_import)
    code = "def analyze(data):\n    return data"
    guide = plain_guide(NAME, "Compare", "Compare sales.")
    requested = {"implementation": "python", "version": "0.1.0", "content": code, "skill_markdown": guide}
    with TestClient(app(tmp_path, provider)) as client:
        fields = {key: value for key, value in requested.items() if key != "version"}
        draft = client.post("/methods", json={**fields, "name": NAME, "label": "Compare",
                                              "description": "Compare sales", "authoring": "plain"})
        assert draft.status_code == 201, draft.text
        revision = draft.json()["revision"]
        assert client.put(SOURCE, json=requested).status_code == 400
        assert client.put(SOURCE, json={**requested, "reviewed": True}).status_code == 409
        malformed = {**requested, "reviewed": True, "revision": revision, "skill_markdown": "broken"}
        assert client.put(SOURCE, json=malformed).status_code == 400
        assert not checked and client.get(SOURCE).json()["draft"]["revision"] == revision
        written = client.put(SOURCE, json={**requested, "reviewed": True, "revision": revision})
        assert written.status_code == 200, written.text
        current = client.get(SOURCE).json()
        assert current["authoring"] == "plain" and current["draft"] is None
        assert current["code"]["files"][0]["content"] == code
        assert checked == [code]
    with TestClient(app(tmp_path, provider)) as client:
        assert client.get(SOURCE).json()["draft"] is None
        assert client.get("/methods:drafts").json() == []
        assert checked == [code]


async def test_two_checked_source_writes_do_not_overwrite_the_same_base(tmp_path, monkeypatch):
    store = MethodAssets(tmp_path, MethodRegistry())
    original = MethodWriteRequest.model_validate(skill("1.0.0", "Original"))
    await store.write_source(NAME, original, "author")
    validate = store._validate
    ready = asyncio.Event()
    checks = 0

    async def concurrent_validation(value):
        nonlocal checks
        checks += 1
        if checks == 2:
            ready.set()
        await ready.wait()
        return await validate(value)

    monkeypatch.setattr(store, "_validate", concurrent_validation)
    revisions = [MethodWriteRequest.model_validate({**skill("1.0.1", body), "base_version": "1.0.0"})
                 for body in ("First revision", "Second revision")]
    results = await asyncio.gather(*(store.write_source(NAME, change, "author") for change in revisions), return_exceptions=True)
    assert sum(isinstance(value, AssetConflict) for value in results) == 1
    assert [version["version"] for version in store.history(NAME)] == ["1.0.0", "1.0.1"]


def test_method_source_permissions_use_the_verified_caller(tmp_path, provider):
    settings = replace(shared_settings(tmp_path), method_assets_dir=str(tmp_path / "assets"))
    application = create_app(settings, provider)
    idp = FakeIdP()
    application.state.login.oidc.transport = httpx.MockTransport(idp.handler)
    with TestClient(application, base_url="https://testserver") as client:
        sign_in(client, idp, ["example-admins"])
        assert client.get("/methods:capabilities").json() == {"create": True}
        original = skill("1.0.0", "Original")
        assert client.put(SOURCE, json=original).status_code == 200
        client.cookies.clear()
        sign_in(client, idp, ["example-readers"], sub="viewer")
        assert client.get("/methods:capabilities").json() == {"create": False}
        assert client.get(SOURCE).json()["permissions"]["write"] is False
        assert client.put(SOURCE, json={**skill("1.0.1", "Change"), "base_version": "1.0.0"}).status_code == 403
        assert client.delete(f"/methods/{NAME}", params={"base_version": "1.0.0"}).status_code == 403
