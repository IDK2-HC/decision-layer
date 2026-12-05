"""Git-loaded tools, group scopes, retired authoring, and preserved DB/Run evidence."""
import asyncio
from hashlib import sha256

import pytest

from tests.unit.test_authentik_spaces import GROUPS, setup as _team_setup
from decision_layer.methods.skills import SkillMethod
from decision_layer.methods.registry import MethodRegistry
from decision_layer.tools.library import ToolLibrary


setup = _team_setup
from decision_layer.team.library import InvalidTeamAsset


def skill(name='marketing.review', version='1.0.0'):
    return f'---\nname: {name}\nversion: {version}\ndescription: Review the selected metric by department.\nquery_execution: true\n---\nInspect the selected metric and retain query evidence.\n'


def installed(client, space, version='1.0.0'):
    method = SkillMethod(skill(version=version))
    method.manifest.space = space['id']
    method.definition_path = '/operator/project/methods/review/SKILL.md'
    client.app.state.team_library.registry.register(method)
    client.app.state.team_library.installed[method.manifest.name] = method
    return method


def create_sales(client):
    response = client.post('/spaces', json={'name': 'Sales', 'bindings': [{'group': GROUPS[3], 'role': 'manager'}]})
    assert response.status_code == 201, response.text


def seed_legacy(client, space):
    create_sales(client)
    text = skill()
    caller = client.get('/me').json()['subject']
    release = {'version': '1.0.0', 'content': text, 'sha256': sha256(text.encode()).hexdigest(), 'published_by': caller, 'published_at': '2026-11-06T00:00:00Z'}
    doc = {'id': 'skill_original', 'kind': 'skill', 'name': 'marketing.review', 'space': space['id'], 'revision': 2,
           'status': 'published', 'content': text, 'draft_version': '1.0.0', 'created_by': caller,
           'published': release, 'releases': [release], 'updated_at': '2026-11-06T00:00:00Z'}
    asyncio.run(client.app.state.team_library.store.save(doc, 0, {'asset_id': doc['id'], 'action': 'publish', 'actor': caller}))
    return doc


def test_project_files_choose_active_version_and_preserve_old_data(setup):
    client, login, directory, space = setup
    legacy = seed_legacy(client, space)
    method = installed(client, space, '1.0.1')
    lib = client.app.state.team_library
    before = asyncio.run(lib.store.list())
    asyncio.run(lib.restore())
    assert asyncio.run(lib.store.list()) == before
    assert lib.registry.get('marketing.review') is method
    assert lib.registry.get('marketing.review', '1.0.0').guide.sha256 == legacy['published']['sha256']
    login(2)
    tool = client.get('/tools/marketing.review').json()
    assert tool['version'] == '1.0.1' and tool['origin'] == 'project'
    assert not any(tool['permissions'][key] for key in ('edit', 'submit', 'review', 'publish', 'propose'))
    assert client.get('/tools').json()['proposals'] == []
    assert client.get('/tool-assets/skill_original').json()['published']['content'] == skill()
    login(4)
    assert client.get('/tools/marketing.review').status_code == 404
    assert client.get('/tool-assets/skill_original').status_code == 403


def test_removed_file_is_not_reactivated_from_historical_db(setup):
    client, login, directory, space = setup
    seed_legacy(client, space)
    lib = client.app.state.team_library
    asyncio.run(lib.restore())
    assert 'marketing.review' not in lib.registry._methods
    assert lib.registry.get('marketing.review', '1.0.0').manifest.space == space['id']
    assert client.get('/tools/marketing.review').status_code == 404


def test_same_version_cannot_silently_change_source_or_expose_team_asset_as_common(setup):
    client, login, directory, space = setup
    seed_legacy(client, space)
    method = installed(client, space)
    method.guide.sha256 = 'different'
    with pytest.raises(InvalidTeamAsset, match='conflicts'):
        asyncio.run(client.app.state.team_library.restore())
    method.manifest.space = None
    with pytest.raises(InvalidTeamAsset, match='conflicts'):
        asyncio.run(client.app.state.team_library.restore())


@pytest.mark.parametrize('user', [1, 2, 3])
def test_legacy_authoring_routes_are_absent_for_every_role(setup, user):
    client, login, _directory, space = setup
    login(user)
    endpoints = [('/tool-assets','POST',{}),('/tool-assets/example/draft','PUT',{}),
                 ('/tool-assets/example/submit','POST',{}),('/tool-assets/example/review','POST',{}),
                 ('/tool-assets/example/publish','POST',{}),('/tool-proposals','POST',{}),
                 ('/tool-proposals/example/review','POST',{}),('/tool-proposals/example/link','POST',{}),
                 ('/tool-proposals/example/resolve','POST',{}),
                 ('/spaces/'+space['id']+'/skills','POST',{'content':skill()}),
                 ('/team-assets/example/draft','PUT',{'content':skill()}),
                 ('/team-assets/example/publish','POST',{'revision':1}),
                 ('/spaces/'+space['id']+'/notes','POST',{'title':'Earlier','body':'Text'}),
                 ('/team-assets/example/review','POST',{'revision':1,'decision':'approved','reason':'Earlier'})]
    for path, verb, body in endpoints:
        response = client.request(verb,path,json=body)
        assert response.status_code == 404, (path, response.text)
    assert asyncio.run(client.app.state.team_library.store.list()) == []


def test_project_group_names_resolve_to_existing_teams_and_fail_closed(setup, tmp_path):
    from decision_layer.project import Project
    client, login, directory, space = setup
    (tmp_path/'decision-layer.yaml').write_text('config_version: 2\nname: test_project\ninclude_builtin_methods: false\nmethod_groups:\n  marketing.review: marketing-members\n')
    path=tmp_path/'methods'/'review'/'SKILL.md';path.parent.mkdir(parents=True);path.write_text(skill())
    registry=MethodRegistry();Project.find(tmp_path).load(registry)
    assert registry.get('marketing.review').definition_group == GROUPS[1]
    lib=client.app.state.team_library
    reader=ToolLibrary(lib.store,lib.spaces,registry,lib.runs)
    asyncio.run(reader.restore())
    assert registry.get('marketing.review').manifest.space == space['id']
    registry.get('marketing.review').definition_group='not-bound-to-any-team'
    with pytest.raises(InvalidTeamAsset,match='exactly one'):
        asyncio.run(reader.restore())
    registry.get('marketing.review').definition_group=GROUPS[1]
    response=client.post('/spaces',json={'name':'Ambiguous second team','bindings':[{'group':GROUPS[1],'role':'member'},{'group':GROUPS[3],'role':'manager'}]})
    assert response.status_code==201,response.text
    with pytest.raises(InvalidTeamAsset,match='exactly one'):
        asyncio.run(reader.restore())


def test_team_python_file_executes_through_the_canonical_engine(setup):
    from decision_layer.methods import python_method,DataInput,Column
    from examples.methods.authoring.plain_python import rank_groups
    from tests.support.semantic import AMOUNT,CAT,DT,Q3
    client, login, directory, space = setup
    create_sales(client)
    method=python_method(rank_groups,name='marketing.rank',version='1.0.0',inputs={'data':DataInput(columns={'value':Column(source='measure'),'group':Column(source='dimension')})})
    method.definition_group=GROUPS[1];method.definition_path='/operator/project/methods/rank/method.py'
    lib=client.app.state.team_library;lib.registry.register(method);lib.installed[method.manifest.name]=method
    asyncio.run(lib.restore());login(2)
    response=client.post('/methods/marketing.rank:run?wait=10',json={'question':'Rank departments','bindings':{'value':AMOUNT,'group':CAT},'scope':{'time_dimension':DT,'date_range':list(Q3)}})
    assert response.status_code==200,response.text
    result=response.json();assert result['status']=='success' and result['primary']['data']
    run=client.get('/runs/'+result['run_id']).json();assert run['space']==space['id']
    login(3);assert client.get('/runs/'+run['id']).status_code==404
    login(4);assert client.get('/methods/marketing.rank').status_code==403
