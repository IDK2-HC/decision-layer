"""Exercise a clean installed Complete Journey demo against the real local Cube."""

import asyncio
from decimal import Decimal
import json
from math import isclose
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

import httpx

from smoke_mcp import EXPECTED_TOOLS, installed_session, payload

TUTORIAL = "complete-journey-campaign-review"
TUTORIAL_VERSION = "1.0.2"
MODEL = "cube://journey/campaign_household_outcomes/"
CAMPAIGN = MODEL + "campaign_id"
TARGET = MODEL + "targeted"
DATE = MODEL + "campaign_start_date"
MEASURES = [
    MODEL + field
    for field in ("count", "pre_sales_mean", "pre_frequency_mean", "post_sales_mean")
]
PERIOD = ["2001-01-01", "2001-06-30"]
SELECTED = {"member": CAMPAIGN, "operator": "equals", "values": ["8"]}
NEW_METHOD = "journey.review_counts"


def request_goal(goal_id, description, fields):
    return {"id": goal_id, "description": description, "semantic_refs": fields}


def supported(goal_id, indices):
    return {"goal_id": goal_id, "status": "supported", "step_indices": indices}


async def call(client, tool, arguments=None, *, allow_error=False):
    return payload(
        await client.call_tool(tool, arguments or {}), allow_error=allow_error
    )


async def settled(client, run_id):
    for _ in range(10):
        run = await call(client, "get_run", {"run_id": run_id, "wait": True})
        if run["status"] != "running":
            return run
    raise RuntimeError(f"Run {run_id} did not settle.")


def fetch_run(api, run_id):
    response = api.get(f"/runs/{run_id}")
    response.raise_for_status()
    return response.json()


async def verify_tutorial(client, api, source_reference):
    definition = await call(client, "get_recipe", {"name": TUTORIAL})
    assert definition["version"] == TUTORIAL_VERSION
    assert definition["title"] == "Complete Journey 캠페인 성과 검토"
    assert [
        (edge["from_step_id"], edge["to_step_id"], edge["member"])
        for edge in definition["compiled_plan"]["handoffs"]
    ] == [("campaigns", "groups", CAMPAIGN), ("groups", "adjustment", CAMPAIGN)]
    question = "How do subsequent receipts differ for campaign 8 after adjustment?"
    goals = [
        request_goal(
            "adjusted",
            "Compare subsequent receipts, adjusting for prior activity.",
            [MEASURES[-1]],
        )
    ]
    options = await call(client, "find_recipes", {"question": question, "goals": goals})
    assert any(
        item["recipe"] == f"recipe://{TUTORIAL}@{TUTORIAL_VERSION}" for item in options["candidates"]
    ), options
    start = await call(
        client,
        "start_analysis",
        {
            "recipe": f"{TUTORIAL}@{TUTORIAL_VERSION}",
            "question": question,
            "goals": goals,
            "recipe_selection": {
                "reason": "This procedure compares the chosen campaign and adjusts for prior activity.",
                "goal_ids": ["adjusted"],
            },
            "date_range": PERIOD,
            "time_dimension": DATE,
        },
    )
    run_id = start["run_id"]
    pending = (await settled(client, run_id))["awaiting_wiring"]
    name, choice = next(iter(pending["selections"].items()))
    rank = next(
        item["rank"]
        for item in choice["candidates"]
        if any(
            condition["member"] == CAMPAIGN and str(condition["value"]) == "8"
            for condition in item["path"]
        )
    )
    reason = (
        "Campaign 8 is the tutorial reference, with independently checked observations."
    )
    await call(
        client,
        "run_step",
        {
            "run_id": run_id,
            "step_id": pending["step_id"],
            "method": pending["method"],
            "purpose": "Check the observed target-list groups for campaign 8.",
            "goal_ids": ["adjusted"],
            "selection_choices": {name: {"ranks": [rank], "reason": reason}},
        },
    )
    partial = await settled(client, run_id)
    assert partial["active_skill_step"] == pending["step_id"], partial
    step_id = partial["active_skill_step"]
    assert partial["next"]["outputs"]["confirmed_campaign"]["keys"] == {
        "campaign_id": "캠페인 번호"
    }
    query = {
        "run_id": run_id,
        "step_id": step_id,
        "query_id": "cohorts",
        "purpose": "Compare household counts and receipts for the two target-list groups.",
        "spec": {
            "grain": "aggregate",
            "measures": MEASURES,
            "dimensions": [CAMPAIGN, TARGET],
            "time": {"dimension": DATE, "date_range": PERIOD},
            "filters": [SELECTED],
            "limit_rows": 100,
        },
    }
    await call(client, "run_skill_query", query)
    await settled(client, run_id)
    recorded = await call(
        client,
        "get_skill_query",
        {"run_id": run_id, "step_id": step_id, "query_id": "cohorts"},
    )
    assert recorded["status"] == "success", recorded
    rows = recorded["result"]["primary"]["data"]
    assert {str(row[CAMPAIGN]) for row in rows} == {"8"}
    assert {int(row[TARGET]) for row in rows} == {0, 1}
    assert sum(int(row[MEASURES[0]]) for row in rows) == 2008
    indexed = {int(row[TARGET]): row for row in rows}
    source_groups = {
        int(row["targeted"]): row for row in source_reference["campaign_8_reference"]
    }
    assert source_groups.keys() == indexed.keys()
    for group, row in indexed.items():
        source = source_groups[group]
        assert str(source["campaign"]) == "8"
        assert int(row[MEASURES[0]]) == source["households"]
        assert isclose(
            float(row[MEASURES[-1]]), float(source["mean_sales"]), abs_tol=1e-8
        )
    raw = float(indexed[1][MEASURES[-1]]) - float(indexed[0][MEASURES[-1]])
    await call(
        client,
        "finish_skill_step",
        {
            "run_id": run_id,
            "step_id": step_id,
            "reason": "The stored cohorts query verifies campaign 8 and both groups.",
            "outputs": {
                "confirmed_campaign": {
                    "fields": {"campaign_id": CAMPAIGN},
                    "rows": [{"campaign_id": rows[0][CAMPAIGN]}],
                }
            },
        },
    )
    settled_run = await settled(client, run_id)
    answer = next(
        guide
        for guide in settled_run["method_guides"]
        if guide["name"] == "journey.summarize_campaign_review"
    )
    assert answer["sha256"] and "무작위로 제외한 대조군" in answer["markdown"]
    estimate = settled_run["steps"][-1]["result"]["primary"]["data"]
    assert settled_run["steps"][-1]["result"]["status"] == "success", settled_run
    assert estimate["campaign_id"] == "8" and estimate["n_observations"] == 2008
    assert estimate["causal_claim"] == "not_established"
    assert abs(estimate["value"] - 32.46579465777122) < 1e-7
    completed = await call(
        client,
        "complete_run",
        {
            "run_id": run_id,
            "conclusion": {
                "answer": (
                    f"Campaign 8 has an adjusted receipts association of {estimate['value']:.2f}. "
                    "Check recorded exposure or use a randomized holdout before deciding whether to repeat it."
                ),
                "findings": [
                    {"text": f"Selected campaign 8. {reason}", "step_indices": [0]},
                    {
                        "text": f"Both target-list groups were verified. The raw receipts difference is {raw:.2f}.",
                        "step_indices": [1],
                    },
                    {
                        "text": "Adjusted for prior receipts and baskets with 2,008 observations.",
                        "step_indices": [2],
                    },
                ],
                "limitations": [
                    "The data records target-list membership. Association does not establish causation."
                ],
                "goal_outcomes": [supported("adjusted", [2])],
            },
        },
    )
    assert completed["status"] == "completed", completed
    stored = fetch_run(api, run_id)
    assert len(stored["steps"]) == len(stored["query_attempts"]) == 3
    for index in (1, 2):
        assert any(
            evidence.get("selection", {}).get("reason") == reason
            for evidence in stored["steps"][index]["input_resolutions"]
        )
    cohort_queries = stored["steps"][2]["result"]["provenance"]["queries"]
    assert cohort_queries and cohort_queries[0]["compiled_sql"]
    assert stored["query_attempts"][-1]["spec"]["filters"] == [SELECTED]
    assert (
        stored["recipe_snapshot"]["answer"]["method"]
        == "journey.summarize_campaign_review"
    )
    return completed


async def verify_authoring(client, api):
    guide = """---
name: journey.review_counts
version: 1.0.0
label: Review campaign household counts
description: Sort the observed household counts per campaign.
---
# Review campaign counts

Use the requested campaign scope. Return the observed groups and counts.
"""
    saved = await call(
        client,
        "save_method",
        {
            "name": NEW_METHOD,
            "method": {
                "version": "1.0.0",
                "base_version": None,
                "content": "def analyze(data):\n    return data.sort_values('group')[['group', 'value']]\n",
                "skill_markdown": guide,
                "authoring": "plain",
                "implementation": "python",
                "reviewed": True,
            },
        },
    )
    assert saved
    candidate = {
        "name": "qa-web-campaign-counts",
        "version": "1.0.0",
        "title": "QA campaign counts",
        "description": "Display the verified count of eligible households.",
        "authoring": "natural",
        "mode": "pipeline",
        "default_scope": {"date_range": PERIOD, "time_dimension": DATE},
        "semantic_scope": {"required_filters": [SELECTED]},
        "steps": [
            {
                "id": "counts",
                "method": NEW_METHOD,
                "method_version": "1.0.0",
                "purpose": (
                    "Read @campaign_household_outcomes.count "
                    "by @campaign_household_outcomes.campaign_id."
                ),
            }
        ],
        "limits": {"max_steps": 1, "max_queries": 1},
    }
    # Browser and MCP author through the same save contract.
    response = api.put(
        f"/recipes/{candidate['name']}",
        json={"recipe": candidate, "base_version": None},
    )
    assert response.is_success, response.text
    web_recipe = response.json()
    assert web_recipe["compiled_plan"]
    first = await run_counts(client, api, web_recipe)
    await call(
        client,
        "archive_recipe",
        {"name": web_recipe["name"], "base_version": web_recipe["version"]},
    )
    conflict = await call(
        client,
        "save_recipe",
        {"recipe": candidate, "base_version": None},
        allow_error=True,
    )
    assert conflict["error"]["code"] == "RECIPE_VERSION_CONFLICT", conflict
    assert (await call(client, "get_run", {"run_id": first["id"]}))[
        "status"
    ] == "completed"
    candidate["name"] = "qa-mcp-campaign-counts"
    second_recipe = await call(
        client, "save_recipe", {"recipe": candidate, "base_version": None}
    )
    second = await run_counts(client, api, second_recipe)
    assert (
        second["steps"][0]["result"]["primary"]
        == first["steps"][0]["result"]["primary"]
    )
    await call(
        client,
        "archive_recipe",
        {"name": second_recipe["name"], "base_version": second_recipe["version"]},
    )
    await call(client, "archive_method", {"name": NEW_METHOD, "base_version": "1.0.0"})
    assert (await call(client, "get_run", {"run_id": second["id"]}))[
        "status"
    ] == "completed"


async def run_counts(client, api, recipe):
    started = await call(
        client,
        "start_analysis",
        {
            "recipe": f"{recipe['name']}@{recipe['version']}",
            "question": "Check eligible household count for campaign 8.",
            "date_range": PERIOD,
            "time_dimension": DATE,
            "goals": [
                request_goal(
                    "count", "Check the count of eligible observations.", [MEASURES[0]]
                )
            ],
            "recipe_selection": {
                "reason": "The procedure reads the eligible household count.",
                "goal_ids": ["count"],
            },
        },
    )
    run = await settled(client, started["run_id"])
    assert run["steps"][0]["result"]["status"] == "success", run
    await call(
        client,
        "complete_run",
        {
            "run_id": run["run_id"],
            "conclusion": {
                "answer": "Campaign 8 has 2,008 eligible observations.",
                "findings": [
                    {"text": "Read the stored household count.", "step_indices": [0]}
                ],
                "goal_outcomes": [supported("count", [0])],
            },
        },
    )
    stored = fetch_run(api, run["run_id"])
    assert stored["status"] == "completed" and len(stored["query_attempts"]) == 1
    assert stored["steps"][0]["result"]["primary"]["data"] == [
        {"group": "8", "value": 2008.0}
    ]
    return stored


async def verify_direct_cube(client, api):
    metric = "cube://journey/transaction/receipts"
    date = "cube://journey/transaction/analysis_date"
    catalog = await call(client, "get_semantic_catalog")
    assert {metric, date} <= {item["ref"] for item in catalog["objects"]}
    completed = await call(client, "query_cube", {
        "question": "2001년 1월 1일부터 6월 30일까지 소매 매출 합계는?",
        "title": "Complete Journey 소매 매출 직접 조회",
        "spec": {"measures": [metric], "time": {"dimension": date, "date_range": PERIOD}},
    })
    if completed["status"] == "running":
        completed = await settled(client, completed["run_id"])
    assert completed["status"] == "completed", completed
    assert completed["presentation"]["run_link"].startswith("[Decision Layer Run 열기]")
    assert completed["recipe"] is None and completed["steps"] == []
    direct = completed["direct_query"]["result"]
    assert Decimal(str(direct["primary"]["data"][0][metric])) == Decimal("2279905.04")
    stored = fetch_run(api, completed["run_id"])
    assert stored["direct_query"]["result"]["provenance"]["queries"][0]["compiled_sql"]
    assert stored["direct_query"]["spec"]["time"]["date_range"] == PERIOD
    assert len(stored["query_attempts"]) == 1
    assert api.get(completed["run_url"]).is_success
    return completed


async def verify_demo(base, root, reference):
    with httpx.Client(base_url=f"{base}/api", trust_env=False) as api:
        response = api.get("/runs")
        assert response.json() == [], response.text
        print("PASS: first demo start created 0 Runs.", flush=True)
        tools = api.get("/tools").json()
        hidden = set(tools["hidden_by_default"])
        assert hidden == {"analysis.drilldown", "stats.regression_adjustment", "stats.binary_matching"}
        assert {tool["name"] for tool in tools["tools"]} - hidden == {
            "analysis.metric_lookup", "journey.rank_campaigns", "journey.check_campaign_groups",
            "journey.adjust_campaign_receipts", "journey.summarize_campaign_review",
        }
        prefix = "cube://journey/campaign_household_outcomes/"
        catalog = {field["ref"]: field["title"] for field in api.get("/semantic/catalog").json()["objects"]}
        assert catalog[prefix + "post_sales_mean"] == "시작일부터 30일간 가구당 평균 매출"
        assert catalog["cube://journey/transaction/receipts"] == "소매 매출"
        for endpoint in ("/runs", "/runs:query-cube", "/recipes:preview", "/methods/stats.regression_adjustment:run"):
            denied = api.post(endpoint, json={}, headers={"X-Decision-Layer-Client": "mcp", "Origin": base})
            assert denied.status_code == 403, denied.text
            assert denied.json()["error"]["code"] == "AGENT_EXECUTION_REQUIRED"
        assert api.get("/runs").json() == []
        print("PASS: browser execution requests were denied and created 0 Runs.", flush=True)
        async with installed_session(
            base, root / ".decision-layer/mcp-token"
        ) as client:
            print(
                f"PASS: installed MCP exposes exactly {len(EXPECTED_TOOLS)} standard tools.",
                flush=True,
            )
            await verify_direct_cube(client, api)
            print("PASS: Method-free Cube aggregate recorded one Run with SQL and retail sales 2,279,905.04.", flush=True)
            completed = await verify_tutorial(client, api, reference)
            presentation = completed["presentation"]
            assert presentation["run_link"] == f"[Decision Layer Run 열기]({completed['run_url']})"
            assert presentation["verification_details"].startswith("<details>\n<summary>검증 내역</summary>\n")
            print("PASS: completed MCP Run presents its Korean link and verification details by default.", flush=True)
            tutorial_snapshot = fetch_run(api, completed["run_id"])
            print(
                "PASS: campaign 8 tutorial, independent SQL cohort comparison, two handoffs, three recorded queries, n=2008, adjusted association +32.465795.",
                flush=True,
            )
            await verify_authoring(client, api)
            assert fetch_run(api, completed["run_id"]) == tutorial_snapshot
            print(
                "PASS: new plain Python Method saved and executed; archived slug is reserved and prior Runs still load.",
                flush=True,
            )
        response = api.get(completed["run_url"])
        assert response.is_success and "text/html" in response.headers["content-type"]


def available_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def wait_until_seeded(process, root, base):
    deadline = time.monotonic() + 1200
    token = root / ".decision-layer/mcp-token"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                "The installed demo exited before the tutorial was available."
            )
        if token.is_file():
            try:
                with httpx.Client(
                    base_url=f"{base}/api", timeout=5, trust_env=False
                ) as api:
                    response = api.get(f"/recipes/{TUTORIAL}")
                    if response.is_success:
                        return
            except httpx.RequestError:
                pass
        time.sleep(1)
    raise TimeoutError(
        "The installed demo did not publish the tutorial within 1200 seconds."
    )


def main():
    with tempfile.TemporaryDirectory(
        prefix="decision-layer-demo-qa-", dir=os.environ.get("DL_WHEEL_QA_WORKSPACE")
    ) as folder:
        root = Path(folder).resolve() / "sample"
        root.mkdir()
        (root / ".venv").mkdir()
        marker = root / ".venv/preserved.txt"
        marker.write_text("keep virtual environment")
        web_port, cube_port = available_port(), available_port()
        while cube_port == web_port:
            cube_port = available_port()
        host = os.environ.get("DL_WHEEL_QA_HOST", "127.0.0.1")
        base = f"http://{host}:{web_port}"
        log_path = Path(folder) / "demo.log"
        command = [
            sys.executable,
            "-m",
            "decision_layer",
            "demo",
            "--port",
            str(web_port),
            "--cube-port",
            str(cube_port),
        ]
        with log_path.open("w") as log:
            process = subprocess.Popen(
                command,
                cwd=root,
                stdout=log,
                stderr=subprocess.STDOUT,
                env={key: value for key, value in os.environ.items() if key not in {"DL_LOCALE", "ANALYTICA_LOCALE"}},
                start_new_session=True,
            )
        try:
            wait_until_seeded(process, root, base)
            reference = json.loads(
                (root / ".decision-layer/source-reference.json").read_text()
            )
            assert (
                len(reference["tables"]) == 8
                and float(reference["retailer_receipts"]) == 8057463.08
            )
            assert marker.read_text() == "keep virtual environment"
            print(
                "PASS: installed demo verified all 8 Complete Journey tables and the existing virtual environment.",
                flush=True,
            )
            asyncio.run(verify_demo(base, root, reference))
        except Exception:
            print(log_path.read_text())
            raise
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
    print(
        "PASS: installed tour seed, two guarded handoffs, OLS reference, and MCP CRUD."
    )


if __name__ == "__main__":
    main()
