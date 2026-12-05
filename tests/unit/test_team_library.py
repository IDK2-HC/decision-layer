"""Previously authored Notes and publication/audit/Run evidence remain readable."""
import asyncio
from copy import deepcopy
from tests.unit.test_authentik_spaces import setup
from tests.unit.test_tool_management import installed, seed_legacy


def test_existing_notes_and_run_snapshots_are_preserved_without_new_injection(setup):
    client,login,directory,space=setup
    seed_legacy(client,space);installed(client,space);lib=client.app.state.team_library
    login(2);subject=client.get('/me').json()['subject']
    note={'id':'note_original','kind':'note','space':space['id'],'revision':1,'status':'approved',
          'title':'Original title','body':'Original content','created_by':subject,
          'review_reason':'Original decision','updated_at':'2026-11-06T00:00:00Z'}
    asyncio.run(lib.store.save(note,0,{'asset_id':note['id'],'action':'approved','at':note['updated_at']}))
    before=asyncio.run(lib.store.list())
    run=client.post('/runs',json={'question':'Historical analysis','guide':'marketing.review'}).json()
    snapshot={'id':note['id'],'revision':1,'title':note['title'],'body':note['body']}
    async def old_snapshot():
        stored=await lib.runs.store.get(run['id']);stored.team_notes=[snapshot];await lib.runs.store.save(stored)
    asyncio.run(old_snapshot())
    assert client.get('/runs/'+run['id']).json()['team_notes']==[snapshot]
    assert client.get('/spaces/'+space['id']+'/context').json()['notes']==[]
    assert client.get('/tool-proposals/note_original').json()['body']=='Original content'
    assert client.get('/tools').json()['proposals']==[]
    assert asyncio.run(lib.store.list())==before
    assert len(client.get('/tool-assets/note_original/audit').json())==1
    login(4);assert client.get('/tool-proposals/note_original').status_code==403


def test_publication_and_actor_audit_stay_readable_after_file_migration(setup):
    client,login,directory,space=setup
    original=seed_legacy(client,space);method=installed(client,space)
    asyncio.run(client.app.state.team_library.restore())
    assert client.get('/tool-assets/'+original['id']).json()==original
    audit=client.get('/tool-assets/'+original['id']+'/audit').json()
    assert audit[0]['action']=='publish'
    assert client.app.state.team_library.registry.get(method.manifest.name) is method
