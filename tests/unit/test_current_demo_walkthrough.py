"""Exercise a tied Skill selection through the authenticated MCP transport."""

import json

import httpx
import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from decision_layer import console
from decision_layer.api.app import create_app
from decision_layer.core.models import (
    DatasetSpec,
    Filter,
    SemanticCatalog,
    SemanticObject,
    TimeScope,
)
from decision_layer.settings import Settings
from decision_layer.testing import FixtureProvider, QueryFixture


async def test_tied_skill_uses_an_explicit_choice_for_the_next_query(
    tmp_path, monkeypatch
):
    prefix = "cube://quickstart/sales/"
    metric, department, region, date = [
        prefix + name for name in ("revenue", "department", "region", "sold_at")
    ]
    dates = ("2026-03-01", "2026-03-31")
    catalog = SemanticCatalog(
        provider="cube",
        instance="quickstart",
        objects=[
            SemanticObject(
                ref=metric,
                kind="measure",
                data_type="number",
                title="Value",
                metric_kind="additive",
                dimension_refs=[department, region, date],
                time_dimension=date,
            ),
            SemanticObject(
                ref=department, kind="dimension", data_type="string", title="Department"
            ),
            SemanticObject(
                ref=region, kind="dimension", data_type="string", title="Region"
            ),
            SemanticObject(
                ref=date, kind="time_dimension", data_type="time", title="Date"
            ),
        ],
    )

    def spec(dimension, filters=()):
        return DatasetSpec(
            grain="aggregate",
            measures=[metric],
            dimensions=[dimension],
            time=TimeScope(dimension=date, date_range=dates),
            filters=list(filters),
            order=[(metric, "desc"), (dimension, "asc")],
            limit_rows=1000,
        )

    chosen_filter = Filter(member=department, operator="equals", values=["Home"])
    department_query = spec(department)
    region_query = spec(region, [chosen_filter])
    provider = FixtureProvider(
        catalog,
        [
            QueryFixture(department_query, [[1000, "Grocery"], [1000, "Home"]]),
            QueryFixture(region_query, [[610, "North"], [390, "South"]]),
        ],
    )
    token = "fixture-local-agent-token-long-enough"
    token_path = tmp_path / "mcp-token"
    token_path.write_text(token)
    token_path.chmod(0o600)
    settings = Settings(
        database_url="memory",
        recipes_dir=str(tmp_path),
        allow_service_credentials=True,
        cube_api_secret="test-secret-at-least-32-characters",
        local_mcp_token_file=str(token_path),
    )
    monkeypatch.setattr(
        console, "create_app", lambda settings: create_app(settings, provider)
    )
    gateway = console.create_gateway(settings)

    async with (
        gateway.router.lifespan_context(gateway),
        httpx.AsyncClient(
            base_url="http://testserver", transport=httpx.ASGITransport(app=gateway)
        ) as api,
        httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {token}"},
            transport=httpx2.ASGITransport(app=gateway),
        ) as http,
        streamable_http_client("http://testserver/mcp", http_client=http) as (
            read,
            write,
        ),
        ClientSession(read, write) as client,
    ):

        async def call(tool, **args):
            response = await client.call_tool(tool, args)
            assert not response.is_error
            payload = response.structured_content or json.loads(
                response.content[0].text
            )
            assert not payload.get("error"), payload
            return payload

        async def query(step, query_spec):
            await call(
                "run_skill_query",
                run_id=run_id,
                step_id=step,
                query_id="groups",
                purpose="Read observed revenue by group.",
                spec=query_spec.model_dump(mode="json"),
            )
            await call("get_run", run_id=run_id, wait=True)
            return await call(
                "get_skill_query", run_id=run_id, step_id=step, query_id="groups"
            )

        async def open_skill(step, dimension, params=None):
            await call(
                "run_step",
                run_id=run_id,
                step_id=step,
                method="analysis.drilldown",
                purpose=f"Inspect {step}.",
                goal_ids=["leaders"],
                bindings={"metric": metric, "dimensions": [dimension]},
                params=params or {},
            )

        assert (
            await api.post("/runs", json={"question": "No agent context"})
        ).status_code == 403
        await client.initialize()
        run = await call(
            "start_analysis",
            question="Which department and region lead?",
            date_range=list(dates),
            time_dimension=date,
            goals=[
                {
                    "id": "leaders",
                    "description": "Find leading groups",
                    "semantic_refs": [metric],
                }
            ],
        )
        run_id = run["run_id"]
        await open_skill("departments", department)
        groups = (await query("departments", department_query))["result"]["primary"][
            "data"
        ]
        assert [(row[department], row[metric]) for row in groups] == [
            ("Grocery", 1000),
            ("Home", 1000),
        ]
        pending = await call("get_run", run_id=run_id)
        assert (
            pending["status"] == "open"
            and pending["active_skill_step"] == "departments"
        )
        assert len(pending["steps"]) == 1
        await call(
            "finish_skill_step",
            run_id=run_id,
            step_id="departments",
            reason="The user selected Home after seeing the tie.",
            selection={
                "query_id": "groups",
                "row": 1,
                "dimension": department,
                "reason": "Explicit choice after observing a tie.",
            },
        )
        await open_skill(
            "regions",
            region,
            {
                "filters": "$steps.departments.selections.selected_group.evidence.filters",
            },
        )
        regional = (await query("regions", region_query))["result"]["primary"]["data"]
        assert regional[0][region] == "North"
        await call(
            "finish_skill_step",
            run_id=run_id,
            step_id="regions",
            reason="Compared the two recorded regions.",
        )
        await call(
            "complete_run",
            run_id=run_id,
            conclusion={
                "answer": "The departments tied. North leads within the chosen department.",
                "findings": [
                    {
                        "text": "Read the tie and the regional comparison.",
                        "step_indices": [0, 1],
                    }
                ],
                "goal_outcomes": [
                    {
                        "goal_id": "leaders",
                        "status": "supported",
                        "step_indices": [0, 1],
                    }
                ],
            },
        )
        stored = (await api.get(f"/runs/{run_id}")).json()
        assert stored["status"] == "completed" and len(stored["query_attempts"]) == 2
        assert stored["steps"][1]["step"]["params"]["filters"] == [
            chosen_filter.model_dump(mode="json")
        ]

    provider.assert_consumed()
