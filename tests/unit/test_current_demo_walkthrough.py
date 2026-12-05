"""An existing synthetic demo executes only the current query Skills."""

import asyncio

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
from decision_layer.demo.legacy_replay import (
    DATE,
    DEPARTMENT,
    METRIC,
    REGION,
    walkthrough,
)
from decision_layer.settings import Settings
from decision_layer.testing import FixtureProvider, QueryFixture


def test_synthetic_walkthrough_uses_recorded_skills_and_waits_on_tie(
    tmp_path, monkeypatch
):
    catalog = SemanticCatalog(
        provider="cube",
        instance="quickstart",
        objects=[
            SemanticObject(
                ref=METRIC,
                kind="measure",
                data_type="number",
                title="Value",
                metric_kind="additive",
                dimension_refs=[DEPARTMENT, REGION, DATE],
                time_dimension=DATE,
            ),
            SemanticObject(
                ref=DEPARTMENT, kind="dimension", data_type="string", title="Department"
            ),
            SemanticObject(
                ref=REGION, kind="dimension", data_type="string", title="Region"
            ),
            SemanticObject(
                ref=DATE, kind="time_dimension", data_type="time", title="Date"
            ),
        ],
    )
    queries = []
    for dates, department, value, regional in [
        (("2026-01-01", "2026-01-31"), "Home", 6200, 3720),
        (("2026-02-01", "2026-02-28"), "Grocery", 6720, 4032),
    ]:
        for dimension, rows, filters in [
            (DEPARTMENT, [[value, department], [1000, "Other"]], []),
            (
                REGION,
                [[regional, "North"], [1000, "South"]],
                [Filter(member=DEPARTMENT, operator="equals", values=[department])],
            ),
        ]:
            queries.append(
                QueryFixture(
                    DatasetSpec(
                        grain="aggregate",
                        measures=[METRIC],
                        dimensions=[dimension],
                        time=TimeScope(dimension=DATE, date_range=dates),
                        filters=filters,
                        order=[(METRIC, "desc"), (dimension, "asc")],
                        limit_rows=1000,
                    ),
                    rows,
                )
            )
    queries.append(
        QueryFixture(
            DatasetSpec(
                grain="aggregate",
                measures=[METRIC],
                dimensions=[DEPARTMENT],
                time=TimeScope(dimension=DATE, date_range=("2026-03-01", "2026-03-31")),
                order=[(METRIC, "desc"), (DEPARTMENT, "asc")],
                limit_rows=1000,
            ),
            [[1000, "Grocery"], [1000, "Home"]],
        )
    )
    provider = FixtureProvider(catalog, queries)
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

    async def verify():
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
            assert (
                await api.post("/runs", json={"question": "No agent context"})
            ).status_code == 403
            await client.initialize()
            return await walkthrough(client, api)

    evidence = asyncio.run(verify())
    for key in ("january", "february"):
        assert all(
            record["step"]["method"] == "analysis.drilldown"
            for record in evidence[key]["steps"]
        )
    assert evidence["march"]["active_skill_step"] == "departments"
    provider.assert_consumed()
