from decimal import Decimal

from fastapi.testclient import TestClient

from decision_layer.api.app import create_app
from decision_layer.core.models import Run
from decision_layer.core.periods import ExecutionPolicy
from decision_layer.settings import Settings
from tests.support.agent import AgentTestClient
from tests.support.semantic import AMOUNT, COUNT, DT, Q2, Q3, RR, SELLER, FakeProvider
from tests.unit.test_access import bearer


PATH = "/runs:query-cube"
SPEC = {
    "measures": [RR],
    "time": {"dimension": DT, "date_range": list(Q3)},
    "limit_rows": 10,
}


class SqlProvider(FakeProvider):
    async def execute(self, spec, credentials, *, with_sql=False):
        assert with_sql
        dataset = await super().execute(spec, credentials, with_sql=with_sql)
        dataset.provenance[0].compiled_sql = "SELECT 1"
        return dataset


def test_direct_query_records_evidence_and_obeys_run_visibility(cube_meta):
    provider = SqlProvider(cube_meta)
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

        previous_format = {key: item for key, item in run.items() if key != "direct_queries"}
        restored = Run.model_validate(previous_format)
        assert len(restored.direct_queries) == 1
        assert restored.direct_query.result.primary.data == result["primary"]["data"]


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
        assert run["direct_queries"][0]["error"]["code"] == "CAPABILITY_MISSING"
        assert not run["verified_checks"]
        assert len(run["query_attempts"]) == provider.calls == 1
        assert agent.get("/runs/" + run["id"], headers=headers).json() == run


def test_direct_query_obeys_configured_row_limit_and_records_timeout(cube_meta):
    import asyncio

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


def test_multiple_cube_queries_calculate_and_close_one_owned_run(cube_meta, tmp_path):
    provider = SqlProvider(cube_meta)
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'runs.db'}",
        execution_policy=ExecutionPolicy(max_queries=2),
    )
    base_spec = {**SPEC, "measures": [AMOUNT], "time": {"dimension": DT, "date_range": list(Q2)}}
    next_spec = {
        **SPEC, "measures": [AMOUNT, COUNT],
        "filters": [{"member": SELLER, "operator": "equals", "values": ["S1"]}],
    }
    owner = bearer("direct-owner")
    reader = bearer("direct-reader")
    with AgentTestClient(create_app(settings, provider)) as agent:
        first = agent.post(PATH, json={"question": "Compare sales in Q2 and Q3", "spec": base_spec}, headers=owner)
        assert first.status_code == 200, first.text
        run_id = first.json()["id"]
        run_path = f"/runs/{run_id}"
        body = {"run_id": run_id, "spec": next_spec}
        assert agent.post(run_path + ":share", json={"subjects": ["direct-reader"]}, headers=owner).status_code == 200
        assert agent.get(run_path, headers=reader).status_code == 200
        assert agent.post(PATH, json=body, headers=reader).status_code == 404
        assert agent.post(PATH, json={**body, "question": "Unrelated question"}, headers=owner).json()["error"]["code"] == "INVALID_BINDING"
        second = agent.post(PATH, json=body, headers=owner)
        assert second.status_code == 200, second.text
        assert second.json()["id"] == run_id
        assert agent.post(PATH, json=body, headers=owner).json()["error"]["code"] == "QUERY_BUDGET_EXCEEDED"
        assert [run["id"] for run in agent.get("/runs", headers=owner).json()] == [run_id]

    with AgentTestClient(create_app(settings, provider)) as agent:
        run = agent.get(run_path, headers=owner).json()
        assert not run["plan"]["scope"] and not run["steps"] and not run["plan"]["recipe"]
        queries = run["direct_queries"]
        assert [query["id"] for query in queries] == ["query_1", "query_2"]
        assert [query["spec"]["time"]["date_range"] for query in queries] == [list(Q2), list(Q3)]
        assert queries[0]["spec"]["filters"] == []
        assert queries[1]["spec"]["filters"] == next_spec["filters"]
        assert len(run["query_attempts"]) == len(run["verified_checks"]) == provider.calls == 2
        base = {"query_id": "query_1", "measure": AMOUNT}
        comparison = {"query_id": "query_2", "measure": AMOUNT}
        completion = {"conclusion": {"answer": "Q3 sales decreased over the selected scope."}}
        difference = {"operation": "difference", "base": base, "comparison": comparison}
        for invalid_cell in ({"row": 10}, {"query_id": "query_99"}, {"measure": COUNT}):
            bad = {**difference, "comparison": {**comparison, **invalid_cell}}
            error = agent.post(run_path + ":complete", json={**completion, "calculations": [bad]}, headers=owner)
            assert error.json()["error"]["code"] == "INVALID_BINDING", error.text
        for field in ("value", "formula", "base_value", "comparison_value"):
            spoofed = {**difference, field: "9999"}
            error = agent.post(run_path + ":complete", json={**completion, "calculations": [spoofed]}, headers=owner)
            assert error.status_code == 422, error.text
        assert not agent.get(run_path, headers=owner).json()["direct_calculations"]
        calculations = [difference, {**difference, "operation": "percent_change"}]
        result = agent.post(run_path + ":complete", json={**completion, "calculations": calculations}, headers=owner)
        assert result.status_code == 200, result.text
        stored = agent.get(run_path, headers=owner).json()
        assert stored["direct_queries"] == queries
        assert stored["conclusion"]["answer"] == completion["conclusion"]["answer"]
        amount, percent = stored["direct_calculations"]
        assert (Decimal(amount["base_value"]), Decimal(amount["comparison_value"])) == (Decimal("15000000"), Decimal("1000000"))
        assert Decimal(amount["value"]) == Decimal("-14000000")
        assert percent["formula"] == "(comparison - base) / base * 100"
        assert Decimal(percent["value"]).quantize(Decimal("0.01")) == Decimal("-93.33")
        assert agent.post(PATH, json=body, headers=owner).json()["error"]["code"] == "RUN_CLOSED"
        assert agent.post(run_path + ":complete", json=completion, headers=owner).json()["error"]["code"] == "RUN_CLOSED"


def test_zero_baseline_failure_leaves_direct_run_available(cube_meta):
    provider = SqlProvider(cube_meta)
    owner = bearer("direct-owner")
    with AgentTestClient(create_app(Settings(database_url="memory"), provider)) as agent:
        first = agent.post(PATH, json={
            "question": "Compare order counts",
            "spec": {**SPEC, "measures": [COUNT], "filters": [
                {"member": SELLER, "operator": "equals", "values": ["no-match"]},
            ]},
        }, headers=owner).json()
        run_id = first["id"]
        agent.post(PATH, json={"run_id": run_id, "spec": {**SPEC, "measures": [COUNT]}}, headers=owner)
        run_path = f"/runs/{run_id}"
        response = agent.post(run_path + ":complete", json={
            "conclusion": {"answer": "Compare order counts."},
            "calculations": [{
                "operation": "percent_change",
                "base": {"query_id": "query_1", "measure": COUNT},
                "comparison": {"query_id": "query_2", "measure": COUNT},
            }],
        }, headers=owner)
        assert response.json()["error"]["code"] == "INVALID_BINDING", response.text
        run = agent.get(run_path, headers=owner).json()
        assert len(run["direct_queries"]) == 2
        assert run["conclusion"]["source"] == "execution"
        assert not run["direct_calculations"]
