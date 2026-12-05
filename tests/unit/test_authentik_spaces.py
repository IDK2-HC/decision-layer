"""Real OIDC/cookie/token paths against a deterministic read-only authentik API."""
from dataclasses import replace
from copy import deepcopy
import json

import httpx
import jwt
import pytest
from tests.support.agent import AgentTestClient

from decision_layer.api.app import create_app
from decision_layer.login.directory import AuthentikDirectory, DirectoryUnavailable
from decision_layer.login.sessions import Person
from decision_layer.login.tokens import open_token_store
from decision_layer.settings import DirectorySettings
from decision_layer.spaces.models import Space, SpaceConflict
from decision_layer.spaces.store import open_space_store
from tests.support.semantic import FakeProvider, Q3
from tests.unit.test_shared_login import FakeIdP, shared_settings, sign_in, CUBE_SECRET
from tests.unit.test_recipe_authoring import recipe

GROUPS = ["example-admins", "marketing-members", "marketing-managers", "sales-managers"]


class Directory:
    def __init__(self):
        self.users = {i: {"pk": i, "username": name, "name": name.title(), "email": name + "@example.test", "is_active": True,
                         "groups_obj": [{"name": group} for group in groups]}
                      for i, (name, groups) in enumerate([
                          ("operator", [GROUPS[0]]), ("member", [GROUPS[1]]), ("manager", [GROUPS[2]]),
                          ("sales", [GROUPS[3]]), ("outsider", []), ("inactive", [GROUPS[1]]),
                      ], 1)}
        self.users[6]["is_active"] = False
        self.requests = []
        self.fail = False

    def handler(self, request):
        self.requests.append(request)
        assert request.method == "GET"
        assert request.headers["authorization"] == "Bearer directory-secret"
        if self.fail:
            return httpx.Response(403, text="sensitive provider failure")
        path = request.url.path
        if path == "/api/v3/core/groups/":
            values = [{"name": name} for name in GROUPS if request.url.params.get("name", name) == name
                      and request.url.params.get("search", "") in name]
        elif path == "/api/v3/core/users/":
            values = [deepcopy(u) for u in self.users.values() if request.url.params.get("search", "").lower() in u["username"]
                      and (not request.url.params.get("groups_by_name") or request.url.params["groups_by_name"] in [g["name"] for g in u["groups_obj"]])]
        else:
            user = self.users.get(int(path.strip("/").split("/")[-1]))
            return httpx.Response(200, json=user) if user else httpx.Response(404)
        page = int(request.url.params.get("page", 1))
        size = 2
        return httpx.Response(200, json={"results": values[(page-1)*size:page*size],
                                        "pagination": {"current": page, "count": len(values), "next": page + 1 if page*size < len(values) else 0}})


@pytest.fixture
def setup(cube_meta, tmp_path, query_methods):
    settings = shared_settings(tmp_path, cube_groups_mode="identity")
    settings = replace(settings, directory=DirectorySettings(url="https://idp.example", token="directory-secret"))
    provider = FakeProvider(cube_meta)
    app = create_app(settings, provider)
    idp, directory = FakeIdP(), Directory()
    app.state.login.oidc.transport = httpx.MockTransport(idp.handler)
    app.state.login.directory.transport = httpx.MockTransport(directory.handler)
    with AgentTestClient(app, base_url="https://testserver") as client:
        def login(user_id):
            client.cookies.clear()
            idp.claims = {"dl_user_id": user_id}
            return sign_in(client, idp, [], sub=f"account-{user_id}")
        login(1)
        response = client.post("/spaces", json={"name": "Marketing", "bindings": [
            {"group": GROUPS[1], "role": "member"}, {"group": GROUPS[2], "role": "manager"}]})
        assert response.status_code == 201, response.text
        yield client, login, directory, response.json()


def test_directory_is_read_only_filtered_paginated_and_platform_only(setup):
    client, login, directory, space = setup
    first = client.get("/admin/directory/groups").json()
    assert first["count"] == 4 and first["has_next"]
    assert client.get("/admin/directory/groups?page=2").json()["page"] == 2
    users = client.get("/admin/directory/users", params={"group": GROUPS[1]}).json()["results"]
    assert {u["username"] for u in users} == {"member", "inactive"}
    assert set(users[0]) == {"id", "username", "name", "email", "active", "groups"}
    assert "directory-secret" not in client.get("/admin/directory/status").text
    login(3)
    assert client.get("/admin/directory/users").status_code == 403
    assert client.get("/admin/directory/groups").status_code == 403
    assert client.get(f'/spaces/{space["id"]}/members', params={"group": GROUPS[1]}).status_code == 200
    assert client.get(f'/spaces/{space["id"]}/members', params={"group": GROUPS[3]}).status_code == 403
    assert client.put('/spaces/' + space['id'], json=space).status_code == 422  # strict body forbids identity fields
    assert all(r.method == "GET" for r in directory.requests)


def test_account_preview_and_authenticated_checks_do_not_impersonate(setup):
    client, login, directory, space = setup
    preview = client.get("/admin/permissions/users/2").json()
    assert preview["mode"] == "preview" and preview["spaces"][0]["read"] and not preview["spaces"][0]["manage"]
    assert client.get("/me").json()["subject"] == "oidc:account-1"
    assert login(2).status_code == 302  # binding alone permits login; no hardcoded user_groups entry
    me = client.get("/me/permissions").json()
    assert me["caller"]["idp_groups"] == [GROUPS[1]] == me["caller"]["groups"]
    assert me["caller"]["space_roles"] == {space["id"]: "member"}
    check = f'/spaces/{space["id"]}/permissions:check'
    assert client.post(check, json={"action": "read"}).status_code == 200
    assert client.post(check, json={"action": "manage"}).status_code == 403
    assert client.get("/admin/permissions/users/3").status_code == 403
    assert client.post("/me/permissions:test-cube").status_code == 200
    assert login(3).status_code == 302
    assert client.post(check, json={"action": "manage"}).status_code == 200
    assert login(5).status_code == 403
    assert login(6).status_code == 403


def test_binding_changes_are_atomic_audited_and_revalidate_group_names(setup):
    client, login, directory, space = setup
    path = '/spaces/' + space['id']
    body = {k: space[k] for k in ("name", "bindings", "revision")}
    body['bindings'][0]['role'] = 'manager'
    assert client.put(path, json=body).status_code == 200
    assert client.put(path, json=body).status_code == 409
    audit = client.get(path + '/audit').json()
    assert len(audit) == 2 and audit[0]['actor_groups'] == ['example-admins']
    assert audit[0]['before']['bindings'][0]['role'] == 'member'
    body['revision'] = 2
    body['bindings'][0]['group'] = 'invented-group'
    assert client.put(path, json=body).status_code == 422
    assert client.get(path).json()['revision'] == 2
    login(2)
    assert client.post(path + '/permissions:check', json={'action': 'manage'}).status_code == 200
    assert client.put(path, json=body).status_code == 403  # managers cannot change the role boundary


def test_live_revocation_affects_sessions_and_personal_tokens_and_cube_groups(setup):
    client, login, directory, space = setup
    login(3)
    page = client.post('/auth/tokens', content='label=test', headers={'Origin': 'https://dl.example'}, follow_redirects=False)
    token = page.text.split('<pre>', 1)[1].split('</pre>', 1)[0]
    auth = {'Authorization': 'Bearer ' + token}
    assert client.get('/me', headers=auth).json()['space_roles'][space['id']] == 'manager'
    creds = client.app.state.login.credentials_for(Person('oidc:account-3', 'user', groups=(GROUPS[2],), directory_id=3))
    assert jwt.decode(creds.bearer(), CUBE_SECRET, algorithms=['HS256'])['cube_groups'] == [GROUPS[2]]
    directory.users[3]['groups_obj'] = [{'name': GROUPS[1]}]
    assert client.get('/me', headers=auth).json()['space_roles'][space['id']] == 'member'
    assert client.post(f'/spaces/{space["id"]}/permissions:check', headers=auth, json={'action': 'manage'}).status_code == 403
    directory.users[3]['is_active'] = False
    assert client.get('/me', headers=auth).status_code == 401
    assert client.get('/me').status_code == 401


def test_outage_does_not_authorize_from_stale_membership_or_leak_upstream_body(setup):
    client, login, directory, space = setup
    directory.fail = True
    result = client.get('/me')
    assert result.status_code == 503 and 'sensitive provider failure' not in result.text


def test_recipes_obey_space_roles_for_browser_and_tokens(setup):
    client, login, directory, space = setup
    rec = recipe().model_copy(update={'space': space['id'], 'status': 'draft'})
    body = {'recipe': rec.model_dump(mode='json'), 'base_version': None}
    login(2)
    assert client.put('/recipes/' + rec.name, json=body).status_code == 403
    login(3)
    saved = client.put('/recipes/' + rec.name, json=body)
    assert saved.status_code == 200 and saved.json()['status'] == 'published'
    login(1)
    sales = client.post('/spaces', json={'name':'Sales', 'bindings':[{'group':GROUPS[3], 'role':'manager'}]}).json()
    login(4)
    assert client.get('/recipes').json() == []
    assert client.get('/recipes/' + rec.name).status_code == 403
    assert client.get('/recipes/' + rec.name + '/reuse').status_code == 403
    assert client.post('/runs', json={'recipe':rec.name, 'scope':{'date_range':list(Q3)}}).status_code == 403
    assert client.post('/recipes:preview', json={'recipe':rec.model_dump(mode='json'), 'step_index':0, 'scope':{'date_range':list(Q3)}}).status_code == 403
    assert client.put('/recipes/' + rec.name, json={**body, 'recipe':{**body['recipe'], 'space':sales['id'], 'version':'1.0.2'}, 'base_version':'1.0.1'}).status_code == 403
    login(2)
    result = client.post('/runs', json={'recipe':rec.name, 'scope':{'date_range':list(Q3)}})
    assert result.status_code == 200, result.text
    run = result.json()
    assert run['caller']['idp_groups'] == [GROUPS[1]] and run['recipe_snapshot']['space'] == space['id']
    assert client.post('/runs/' + run['id'] + ':share', json={'subjects':['oidc:account-4']}).status_code == 200
    login(4)
    assert client.get('/runs/' + run['id']).status_code == 403  # sharing cannot bypass the Recipe's space
    login(3)
    assert client.get('/runs/' + run['id']).status_code == 404  # managers cannot read another person's private Run


@pytest.mark.parametrize('persistent', [False, True])
async def test_space_and_token_storage_survive_restart_and_keep_history(tmp_path, persistent):
    url = 'sqlite:///' + str(tmp_path / 'state.db') if persistent else 'memory'
    store = open_space_store(url)
    first = Space(id='auto', name='Marketing', bindings=[{'group':'marketing-managers','role':'manager'}], revision=1, updated_at='now', updated_by='operator')
    await store.save(first, 0, {'space_id':'auto', 'revision':1})
    with pytest.raises(SpaceConflict):
        await store.save(first, 0, {})
    loaded = open_space_store(url) if persistent else store
    assert (await loaded.list())[0] == first
    assert await loaded.audit('auto') == [{'space_id':'auto', 'revision':1}]
    tokens = open_token_store(url)
    person = Person('oidc:user','user',groups=('marketing-members',),directory_id=42)
    token, record = await tokens.create(person,'test',1)
    loaded_tokens = open_token_store(url) if persistent else tokens
    assert (await loaded_tokens.verify(token)).person() == person
    if persistent:
        doc = json.loads(tokens.db.execute('SELECT doc FROM access_tokens').fetchone()[0])
        assert 'groups' not in doc and 'directory_id' not in doc  # previous image rollback compatibility


@pytest.mark.parametrize('url', ['http://idp.example','https://user:pass@idp.example','https://idp.example/path','https://idp.example?url=x'])
def test_directory_rejects_unsafe_origins(url):
    with pytest.raises(ValueError):
        DirectorySettings(url=url,token='secret').validate()


async def test_directory_refuses_redirects_and_missing_group_details():
    directory = AuthentikDirectory(DirectorySettings(url='https://idp.example',token='secret'))
    seen = []
    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(302, headers={'Location':'https://evil.example/'})
    directory.transport = httpx.MockTransport(handler)
    with pytest.raises(DirectoryUnavailable):
        await directory.get_user(1)
    assert len(seen) == 1
    with pytest.raises(DirectoryUnavailable):
        directory.user({'pk':1,'username':'bad','is_active':True})


def test_recipe_scope_cannot_change_via_version_save_or_hand_authored_yaml(setup, tmp_path):
    from decision_layer.recipes.loader import RecipeStore, InvalidRecipe
    from decision_layer.recipes.authoring import RecipeConflict
    import yaml
    client, login, directory, space = setup
    store = RecipeStore(tmp_path / 'scopes', 'cube', 'local')
    first = recipe().model_copy(update={'space':space['id']})
    store.save(first,None)
    with pytest.raises(RecipeConflict, match='cannot change spaces'):
        store.save(first.model_copy(update={'space':None,'version':'1.0.1'}),first.version)
    (store.directory / 'mixed.yaml').write_text(yaml.safe_dump(first.model_copy(update={'space':None,'version':'1.0.2'}).model_dump(mode='json')))
    with pytest.raises(InvalidRecipe,match='same space'):
        store.reload()


async def test_remote_mcp_rechecks_directory_before_tool_discovery(setup):
    from decision_layer.mcp.remote import _RequireAccessToken
    client, login, directory, space = setup
    service = client.app.state.login
    token, _ = await service.tokens.create(Person('oidc:account-3','user',directory_id=3),'MCP',1)
    directory.users[3]['is_active'] = False
    called, sent = [], []
    async def downstream(scope, receive, send):
        called.append(True)
    async def send(message):
        sent.append(message)
    await _RequireAccessToken(downstream, service.settings, client.app, service)({'type':'http','headers':[(b'authorization',('Bearer '+token).encode())]},None,send)
    assert not called and sent[0]['status'] == 401
