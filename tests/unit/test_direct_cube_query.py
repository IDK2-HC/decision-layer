from fastapi.testclient import TestClient

from decision_layer.api.app import create_app
from decision_layer.settings import Settings
from tests.support.agent import AgentTestClient
from tests.support.semantic import DT, Q3, RR, FakeProvider
from tests.unit.test_access import bearer


PATH = "/runs:query-cube"
SPEC = {
    "measures": [RR],
    "time": {"dimension": DT, "date_range": list(Q3)},
    "limit_rows": 10,
}


def test_direct_query_records_evidence_and_obeys_run_visibility(cube_meta):
    class Provider(FakeProvider):
        async def execute(self, spec, credentials, *, with_sql=False):
            assert with_sql
            dataset = await super().execute(spec, credentials, with_sql=with_sql)
            dataset.provenance[0].compiled_sql = "SELECT 1"
            return dataset

    provider = Provider(cube_meta)
    settings = Settings(database_url="memory")
    body = {"question": "What is the return rate in Q3?", "spec": SPEC}
    owner = bearer("direct-owner")
    with TestClient(create_app(settings, provider)) as web:
        denied = web.post(PATH, json=body, headers={**owner, "X-Decision-Layer-Client": "mcp"})
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "AGENT_EXECUTION_REQUIRED"
        assert provider.calls == 0

    with AgentTestClient(create_app(settings, provider)) as agent:
        for invalid in (
            {**SPEC, "grain": "entity"},
            {**SPEC, "sql": "SELECT 1"},
            {**SPEC, "time": {"dimension": DT}},
            {**SPEC, "limit_rows": 1001},
        ):
            response = agent.post(PATH, json={**body, "spec": invalid}, headers=owner)
            assert response.status_code == 422, response.text
        assert provider.calls == 0

        response = agent.post(PATH, json=body, headers=owner)
        assert response.status_code == 200, response.text
        run = response.json()
        assert run["status"] == "completed"
        assert not run["steps"] and not run["plan"]["recipe"]
        assert run["direct_query"]["spec"]["time"]["date_range"] == list(Q3)
        result = run["direct_query"]["result"]
        assert RR in result["primary"]["data"][0]
        assert result["provenance"]["method"] is None
        assert result["provenance"]["queries"][0]["compiled_sql"] == "SELECT 1"
        assert len(run["query_attempts"]) == provider.calls == 1
        assert run["verified_checks"][0]["code"] == "QUERY_EXECUTED"

        run_path = "/runs/" + run["id"]
        assert agent.get(run_path, headers=owner).json() == run
        assert agent.get(run_path + "/result", headers=owner).json() == result
        reader = bearer("direct-reader", groups=("limited",))
        assert agent.get(run_path, headers=reader).status_code == 404
        assert agent.post(run_path + ":share", json={"subjects": ["direct-reader"]}, headers=owner).status_code == 200
        assert agent.get(run_path, headers=reader).status_code == 403


def test_direct_query_without_compiled_sql_does_not_return_success(cube_meta):
    provider = FakeProvider(cube_meta)
    app = create_app(Settings(database_url="memory"), provider)
    headers = bearer("direct-owner")
    with AgentTestClient(app) as agent:
        response = agent.post(PATH, json={"question": "What is the return rate?", "spec": SPEC}, headers=headers)
        assert response.status_code == 200, response.text
        run = response.json()
        assert run["status"] == "failed"
        assert run["error"]["code"] == "CAPABILITY_MISSING"
        assert run["direct_query"]["result"] is None
        assert len(run["query_attempts"]) == provider.calls == 1
        assert agent.get("/runs/" + run["id"], headers=headers).json() == run


def test_direct_query_obeys_configured_row_limit_and_records_timeout(cube_meta):
    import asyncio

    from decision_layer.core.periods import ExecutionPolicy

    class Provider(FakeProvider):
        async def execute(self, spec, credentials, *, with_sql=False):
            self.calls += 1
            await asyncio.sleep(1)
            raise AssertionError("The server deadline did not interrupt the query")

    provider = Provider(cube_meta)
    policy = ExecutionPolicy(max_result_rows=10, deadline_seconds=0.2)
    app = create_app(Settings(database_url="memory", execution_policy=policy), provider)
    headers = bearer("direct-owner")
    body = {"question": "What is the return rate?", "spec": SPEC}
    with AgentTestClient(app) as agent:
        response = agent.post(PATH, json={**body, "spec": {**SPEC, "limit_rows": 11}}, headers=headers)
        assert response.json()["error"]["code"] == "INVALID_BINDING"
        assert provider.calls == 0
        assert agent.get("/runs", headers=headers).json() == []

        response = agent.post(PATH, json=body, headers=headers)
        assert response.status_code == 200, response.text
        run = response.json()
        assert run["status"] == "failed" and run["error"]["code"] == "EXECUTION_TIMEOUT"
        assert run["direct_query"]["result"] is None
        assert len(run["query_attempts"]) == provider.calls == 1
        assert run["query_attempts"][0]["error_code"] == "QUERY_INTERRUPTED"
