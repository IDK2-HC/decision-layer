import asyncio
import json
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from decision_layer.api.app import create_app
from decision_layer.methods import isolation
from decision_layer.methods.assets import AssetConflict, MethodAssets, MethodWriteRequest
from decision_layer.methods.isolated_worker import one_job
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


@pytest.mark.parametrize("implementation", ["skill", "python"])
def test_source_handoff_access_for_new_drafts(tmp_path, provider, implementation):
    with TestClient(app(tmp_path, provider)) as client:
        draft = client.post("/methods", json={"name": NAME, "implementation": implementation,
                                              "label": "Compare", "description": "Compare closed weeks."})
        assert draft.status_code == 201, draft.text
        source = client.get(SOURCE).json()
        assert source["version"] is None and source["draft"]["revision"] == draft.json()["revision"]
        assert source["authoring"] == ("plain" if implementation == "python" else None)
        assert source["permissions"]["write"] is True


def test_stored_sdk_draft_remains_readable_and_requires_migration(tmp_path, provider):
    legacy = {
        "name": NAME, "version": "0.1.0", "base_version": None, "revision": "legacy-revision",
        "actor": "author", "space": None, "label": "Compare", "description": "Compare closed weeks.",
        "implementation": "python", "content": "from decision_layer import python_method\n",
        "validation": None,
    }
    stored = tmp_path / "assets" / "drafts" / f"{NAME}.json"
    stored.parent.mkdir(parents=True)
    stored.write_text(json.dumps(legacy), encoding="utf-8")
    with TestClient(app(tmp_path, provider)) as client:
        response = client.get(SOURCE)
        assert response.status_code == 200, response.text
        source = response.json()
        assert source["version"] is source["authoring"] is None
        assert source["draft"] == legacy and source["permissions"]["write"] is False
        checked = client.post(f"/methods/{NAME}/draft:check", json={"revision": legacy["revision"], "reviewed": True})
        assert checked.status_code == 200, checked.text
        assert checked.json()["validation"]["status"] == "fail"
        assert "Migrate" in checked.json()["validation"]["message"]


def test_python_source_write_checks_exact_reviewed_source_and_preserves_compatibility_draft(tmp_path, provider, monkeypatch):
    checked = []

    async def worker(source, tables, options, *, check, timeout):
        checked.append(source)
        assert tables == options == {} and check
        result = one_job({"mode": "check", "source": source, "tables": tables, "options": options, "timeout": timeout})
        assert result["ok"], result
        return result

    monkeypatch.setattr(isolation, "execute_isolated", worker)
    code = 'assert __name__ == "dl_user_method"\n\ndef analyze(data):\n    return data'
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
