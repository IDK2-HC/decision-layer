"""Run current query Skills against the contributor's synthetic demo over MCP."""

import argparse
import asyncio
import json
import os
from pathlib import Path

import httpx
import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ..mcp.local_token import read_local_token

BASE = "cube://quickstart/sales/"
METRIC, DEPARTMENT, REGION, DATE = [
    BASE + name for name in ("revenue", "department", "region", "sold_at")
]
RULE = "$steps.departments.selections.selected_group.evidence.filters"
GOAL = {
    "id": "leaders",
    "description": "Find leading departments and the leading region within the unique first result.",
    "semantic_refs": [METRIC],
}
STEPS = (("departments", DEPARTMENT), ("regions", REGION))


async def call(client, name, **arguments):
    result = await client.call_tool(name, arguments)
    content = result.structured_content or json.loads(result.content[0].text)
    if result.is_error or content.get("error"):
        raise RuntimeError(f"{name}: {content}")
    return content


async def stored_run(client, api, run_id):
    run = await call(client, "get_run", run_id=run_id, wait=True)
    if run["status"] in {"failed", "running"}:
        raise RuntimeError(f"Synthetic run {run_id} did not finish: {run}")
    return await fetch_run(api, run_id)


async def fetch_run(api, run_id):
    response = await api.get(f"/runs/{run_id}")
    response.raise_for_status()
    return response.json()


async def start(client, question, dates, recipe=None):
    if recipe:
        selection = {
            "recipe": recipe,
            "recipe_selection": {
                "reason": "Reuse the recorded department-to-region analysis.",
                "goal_ids": [GOAL["id"]],
            },
        }
    else:
        options = await call(client, "find_recipes", question=question, goals=[GOAL])
        selection = {
            "recipe_review": [
                {
                    "recipe": item["recipe"],
                    "decision": "skipped",
                    "reason": "This contributor replay demonstrates building a new Recipe from a January Run before reusing it in February and March.",
                }
                for item in options["candidates"]
            ]
        }
    run = await call(
        client,
        "start_analysis",
        question=question,
        date_range=dates,
        time_dimension=DATE,
        goals=[GOAL],
        **selection,
    )
    return run["run_id"]


async def read_groups(client, run, step_id, dimension):
    step = next(item["step"] for item in run["steps"] if item["step"]["id"] == step_id)
    result = await call(
        client,
        "run_skill_query",
        run_id=run["id"],
        step_id=step_id,
        query_id="groups",
        purpose="Read revenue by observed group.",
        spec={
            "grain": "aggregate",
            "measures": [METRIC],
            "dimensions": [dimension],
            "time": {
                "dimension": DATE,
                "date_range": run["plan"]["scope"]["date_range"],
            },
            "filters": step["params"].get("filters", []),
            "order": [[METRIC, "desc"], [dimension, "asc"]],
            "limit_rows": 1000,
        },
    )
    if result["status"] == "running":
        await call(client, "get_run", run_id=run["id"], wait=True)
        result = await call(
            client,
            "get_skill_query",
            run_id=run["id"],
            step_id=step_id,
            query_id="groups",
        )
    if result["status"] != "success" or not 0 < result["page"]["total_rows"] < 1000:
        raise RuntimeError(f"The synthetic ranking must be complete: {result}")
    return result["result"]["primary"]["data"]


async def finish_groups(client, run, step_id, dimension, groups):
    selection = {}
    if step_id == "departments":
        if len(groups) > 1 and groups[0][METRIC] == groups[1][METRIC]:
            raise RuntimeError(
                "Synthetic leaders tie; an explicit selection is required."
            )
        selection["selection"] = {
            "query_id": "groups",
            "row": 0,
            "dimension": dimension,
            "reason": "Unique highest observed revenue.",
        }
    await call(
        client,
        "finish_skill_step",
        run_id=run["id"],
        step_id=step_id,
        reason="Compared the recorded query groups.",
        **selection,
    )


async def finish_run(client, api, run_id):
    run = await stored_run(client, api, run_id)
    if run["status"] != "completed":
        department = run["steps"][0]["result"]["primary"]["data"][0][DEPARTMENT]
        await call(
            client,
            "complete_run",
            run_id=run_id,
            conclusion={
                "source": "execution",
                "answer": f"{department} leads revenue, and North leads within it.",
                "findings": [
                    {
                        "text": "Compared revenue across departments.",
                        "step_indices": [0],
                    },
                    {
                        "text": "Compared regions within the selected department.",
                        "step_indices": [1],
                    },
                ],
                "goal_outcomes": [
                    {
                        "goal_id": GOAL["id"],
                        "status": "supported",
                        "step_indices": [0, 1],
                    }
                ],
                "limitations": [
                    "Synthetic ranking only. Observed revenue does not establish causes."
                ],
            },
        )
        run = await stored_run(client, api, run_id)
    return run


def check_run(run, department, amount, north):
    assert run["status"] == "completed", run
    a, b = run["steps"]
    assert a["result"]["primary"]["data"][0][DEPARTMENT] == department
    assert a["result"]["primary"]["data"][0][METRIC] == amount
    assert b["result"]["primary"]["data"][0][REGION] == "North"
    assert b["result"]["primary"]["data"][0][METRIC] == north
    assert b["step"]["params"]["filters"] == [
        {"member": DEPARTMENT, "operator": "equals", "values": [department]}
    ]
    assert all(record["skill"] for record in run["steps"])


async def walkthrough(client, api):
    first_id = await start(
        client,
        "Which department leads, and which regions lead within it?",
        ["2026-01-01", "2026-01-31"],
    )
    for step_id, dimension in STEPS:
        await call(
            client,
            "run_step",
            run_id=first_id,
            step_id=step_id,
            method="analysis.drilldown",
            purpose="Inspect observed groups.",
            goal_ids=[GOAL["id"]],
            bindings={"metric": METRIC, "dimensions": [dimension]},
            params={"filters": RULE} if step_id == "regions" else {},
        )
        run = await stored_run(client, api, first_id)
        groups = await read_groups(client, run, step_id, dimension)
        await finish_groups(client, run, step_id, dimension, groups)
    first = await finish_run(client, api, first_id)
    check_run(first, "Home", 6200, 3720)

    candidate = (await call(client, "get_recipe", from_run=first_id))["recipe"]
    assert candidate.get("source_question") is None
    recipe = await call(client, "save_recipe", recipe=candidate)
    assert recipe["steps"][1]["params"]["filters"] == RULE

    second_id = await start(
        client,
        "Repeat for February",
        ["2026-02-01", "2026-02-28"],
        recipe["name"],
    )
    for step_id, dimension in STEPS:
        run = await stored_run(client, api, second_id)
        assert run["active_skill_step"] == step_id
        groups = await read_groups(client, run, step_id, dimension)
        await finish_groups(client, run, step_id, dimension, groups)
    second = await finish_run(client, api, second_id)
    check_run(second, "Grocery", 6720, 4032)

    tied_id = await start(
        client,
        "Inspect March with tied leaders",
        ["2026-03-01", "2026-03-31"],
        recipe["name"],
    )
    tied = await stored_run(client, api, tied_id)
    rows = await read_groups(client, tied, "departments", DEPARTMENT)
    assert len(rows) > 1 and rows[0][METRIC] == rows[1][METRIC]
    tied = await stored_run(client, api, tied_id)
    assert tied["status"] == "open" and tied["active_skill_step"] == "departments"
    assert (await fetch_run(api, first_id))["steps"] == first["steps"]
    return {"january": first, "recipe": recipe, "february": second, "march": tied}


async def replay(api_url):
    token = read_local_token(os.environ["DL_LOCAL_MCP_TOKEN_FILE"])
    async with httpx.AsyncClient(base_url=api_url, timeout=30, trust_env=False) as api:
        async with (
            httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {token}"},
                timeout=120,
                trust_env=False,
            ) as http,
            streamable_http_client(f"{api_url}/mcp", http_client=http) as (read, write),
            ClientSession(read, write) as client,
        ):
            await client.initialize()
            return await walkthrough(client, api)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--web", default="http://localhost:3100")
    parser.add_argument(
        "--output",
        type=Path,
        help="Write the full synthetic execution evidence as JSON",
    )
    args = parser.parse_args()
    evidence = asyncio.run(replay(args.api.rstrip("/")))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(evidence, indent=2) + "\n")
    for month in ("january", "february", "march"):
        print(f"{month.title():9} {args.web}/runs/{evidence[month]['id']}")
    print(
        "PASS: authenticated MCP, recorded Cube queries, saved Recipe, fresh selection, tie handling, immutable prior steps."
    )


if __name__ == "__main__":
    main()
