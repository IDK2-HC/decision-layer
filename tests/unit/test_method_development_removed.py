"""Retired generated-code workflow stays unreachable; historical evidence survives."""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from decision_layer.api.app import create_app
from decision_layer.core.models import AnalysisGoal, GoalOutcome, RunConclusion
from decision_layer.methods import InvalidBinding
from decision_layer.settings import Settings
from tests.support.api import client
from tests.support.runs import engine, SCOPE, ME
from tests.support.semantic import CREDS


@pytest.mark.parametrize('method,path', [
    ('GET', '/method-development'), ('GET', '/method-development/old-draft'),
    ('POST', '/runs/old-run/method-development'),
    ('POST', '/method-development/old-draft/trials'),
    ('POST', '/method-development/old-draft/actions'),
])
def test_retired_endpoints_do_not_dispatch_any_code(cube_meta, method, path):
    c = client(cube_meta, secret='test')
    response = c.request(method, path, json={'source': "raise RuntimeError('must not execute')"})
    assert response.status_code == 404
    assert not hasattr(c.app.state, 'development')


async def test_mcp_offers_managed_authoring_without_unmanaged_development_tools():
    from decision_layer.mcp.server import mcp, INSTRUCTIONS
    names = {tool.name for tool in await mcp.list_tools()}
    retired = {'create_method_draft', 'save_method_draft', 'check_method_draft', 'publish_method_draft',
               'trial_method_draft', 'get_method_development', 'manage_method_development'}
    assert 'save_method' in names
    assert retired.isdisjoint(names)
    assert not any(name in INSTRUCTIONS for name in retired)


def test_startup_preserves_archived_development_rows(provider, tmp_path):
    path = tmp_path / 'records.sqlite'
    document = {'id': 'old-draft', 'status': 'deployed', 'source': 'historical source'}
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE method_development (id TEXT PRIMARY KEY, revision INTEGER, doc TEXT)')
        db.execute('INSERT INTO method_development VALUES (?, ?, ?)', ('old-draft', 7, json.dumps(document)))
        db.execute('CREATE TABLE method_development_audit (seq INTEGER PRIMARY KEY, asset_id TEXT, doc TEXT)')
        db.execute('INSERT INTO method_development_audit VALUES (1, ?, ?)', ('old-draft', '{"action":"deployed"}'))
    settings = Settings(database_url=f'sqlite:///{path}', recipes_dir=str(tmp_path / 'recipes'), allow_service_credentials=True)
    with TestClient(create_app(settings, provider)) as c:
        assert c.get('/health').status_code == 200
    with sqlite3.connect(path) as db:
        assert json.loads(db.execute('SELECT doc FROM method_development').fetchone()[0]) == document
        assert db.execute('SELECT COUNT(*) FROM method_development_audit').fetchone()[0] == 1


async def test_historical_trial_evidence_stays_readable(provider, tmp_path):
    from decision_layer.runs.goals import validate_outcomes
    e = engine(provider, recipes_dir=tmp_path)
    run = await e.start(CREDS, ME, recipe=None, question='Historical calculation', scope=SCOPE,
                        goals=[AnalysisGoal(id='goal', description='Concentration')])
    run.experimental_results = [{'id': 'old-trial', 'source': 'historical source', 'result': {'status': 'success'}}]
    await e.store.save(run)
    restored = await e.store.get(run.id)
    assert restored.experimental_results == run.experimental_results
    conclusion = RunConclusion(answer='Historical experiment', goal_outcomes=[
        GoalOutcome(goal_id='goal', status='provisional', trial_ids=['old-trial'], reason='Not approved')])
    validate_outcomes(restored, conclusion)
    missing = RunConclusion(answer='Historical experiment', goal_outcomes=[
        GoalOutcome(goal_id='goal', status='provisional', trial_ids=['unknown-trial'], reason='Not approved')])
    with pytest.raises(InvalidBinding):
        validate_outcomes(restored, missing)
