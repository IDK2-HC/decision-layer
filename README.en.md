# HEARTCOUNT Decision Layer

**Give AI agents your team's analytical playbook.**

Decision Layer is an open-source framework for reusable analytics on top of a semantic layer. Define how your team investigates business questions, let AI agents run reviewed methods on fresh data, and inspect the queries, steps, and results behind each analysis.

[![PyPI](https://img.shields.io/pypi/v/decision-layer)](https://pypi.org/project/decision-layer/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://github.com/IDK2-HC/decision-layer/blob/main/pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://github.com/IDK2-HC/decision-layer/blob/main/LICENSE)

[Quickstart](#quickstart) · [Connect an AI agent](#connect-an-ai-agent) · [Add your own analysis](#add-your-own-analysis) · [Documentation](https://decision-layer-docs.vercel.app/) · [한국어](https://github.com/IDK2-HC/decision-layer/blob/main/README.ko.md)

## See what it does

Ask a connected AI agent:

> Use the Complete Journey campaign tutorial to compare 30-day receipts for households on and off the target list for campaign 8. Use campaigns starting from January through June 2001, adjust for prior receipts and shopping frequency, and suggest what to check next.

The Recipe follows four stages:

```text
Python ranks campaign candidates
    → A Skill checks both groups for the selected campaign
    → Python runs an OLS comparison adjusted for prior activity
    → A Skill summarizes the evidence and suggests a next check
```

Open the **Run** to see why campaign 8 was selected, which queries ran, and what passed between stages. The sample result uses 2,008 observations and shows an adjusted association of about +32.47 in subsequent receipts. The data records target-list membership, so the comparison is observational.

The bundled tutorial uses the public Complete Journey retail dataset and a sample analysis calendar. [Explore the sample and its data definitions →](https://github.com/IDK2-HC/decision-layer/tree/main/examples/complete-journey)

## Quickstart

You need **Python 3.11+** and **a running local Docker engine with Compose v2**. Start in an empty directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install decision-layer
decision-layer demo
```

On Windows, use [Docker Desktop with the WSL 2 engine](https://docs.docker.com/desktop/features/wsl/). Enable WSL integration for your Linux distribution, then run these commands in that distribution's terminal with its Python and Docker Unix socket.

The demo loads Complete Journey into PostgreSQL, starts Cube, the Web console and an isolated Python worker, and registers the four-stage tutorial. The first startup downloads container images and sample data, so allow several minutes.

- **[Recipes](http://127.0.0.1:8000/ui/recipes):** inspect the saved campaign procedure and its plan.
- **[Runs](http://127.0.0.1:8000/ui/runs):** the list starts empty. Connect an agent and run the sample question to create your first record.

Press `Ctrl+C` to stop. Run `decision-layer demo` from the same directory to restart with your data and records preserved.

[Full setup guide](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/quickstart.md) · [Use your own Cube connection](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/cube.md)

## Connect an AI agent

Use Claude Code, Codex, or another MCP client. Model access is configured in that client.

Keep the demo running. In another terminal, activate the **same virtual environment** and set these variables to the values printed by the demo. `DL_LOCAL_MCP_TOKEN_FILE` is the path to the token file.

```bash
export DL_API_URL="http://127.0.0.1:8000"
export DL_LOCAL_MCP_TOKEN_FILE="/absolute/path/to/demo/.decision-layer/mcp-token"
```

<details>
<summary><strong>Claude Code</strong></summary>

```bash
claude mcp add --scope user --transport stdio decision-layer \
  --env DL_API_URL="$DL_API_URL" \
  --env DL_LOCAL_MCP_TOKEN_FILE="$DL_LOCAL_MCP_TOKEN_FILE" \
  -- "$(command -v decision-layer-mcp)"
claude mcp list
```

</details>

<details>
<summary><strong>Codex</strong></summary>

```bash
codex mcp add decision-layer \
  --env DL_API_URL="$DL_API_URL" \
  --env DL_LOCAL_MCP_TOKEN_FILE="$DL_LOCAL_MCP_TOKEN_FILE" \
  -- "$(command -v decision-layer-mcp)"
codex mcp list
```

</details>

Open a new session in your client, ask it to list the available Methods, then try the campaign question above. Open the Run link in its answer to inspect the execution.

[Claude Desktop, connection settings, and troubleshooting →](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/mcp.md)

## Why use Decision Layer?

- **Put your team's analytical know-how to work.** Specify the metrics to examine, comparison periods, investigation steps, and rules for choosing what to inspect next.
- **Reuse reviewed Python calculations.** Register your existing analysis or model inference code as a Method. Agents select the inputs and call the registered implementation.
- **Make the analysis inspectable.** Runs retain the applied inputs, Method and Recipe versions, query attempts, results, and validation. Queries that fail remain part of the record.
- **Author and inspect in Web. Run through an agent.** Use Web to write and validate Recipes and review recorded evidence. Connected agents start and continue analyses through MCP.

A semantic layer defines what a metric means and who can query it. Decision Layer adds how your team investigates it. Metric formulas, joins, and data-access rules stay in the semantic layer.

## How it works

```mermaid
flowchart LR
    A["AI agent"] <-->|"MCP · execute"| B["Decision Layer<br/>Methods · Recipes · Runs"]
    W["Web"] <-->|"Author · validate · inspect"| B
    B <-->|"Governed queries"| C["Semantic layer<br/>Cube"]
    C <--> D["Your database / warehouse"]
```

| Building block | What it does |
| --- | --- |
| **Python Method** | `SKILL.md` describes the procedure and `method.py` provides the `analyze(...)` calculation. |
| **Skill Method** | `SKILL.md` guides an agent through work such as recorded queries or evidence summaries. |
| **Recipe** | A saved procedure that combines Methods, instructions and connections between steps. |
| **Run** | One execution, with its question, inputs, queries, results and checks available for inspection. |

The demo includes four starter Methods for metric lookup, drilldown, OLS and matching. It also installs the four campaign tutorial Methods and the `complete-journey-campaign-review` Recipe. Add your own Methods, then combine them into Recipes. [Method guide →](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/methods.md)

Query Skills check scope and permissions through the shared execution path and record the queries they actually run.

## Add your own analysis

Keep editable files for your team's Methods and Recipes together. For example:

```text
my_team/
├── methods/
│   └── rank_groups/
│       ├── SKILL.md
│       └── method.py
└── recipes/
```

Describe the computation in `SKILL.md`:

```markdown
---
name: my_team.rank_groups
version: 1.0.0
description: Rank groups by a metric and retain ties.
---

Return each group, its metric value, and its rank.
```

Write the calculation as an ordinary Python function in `method.py`:

```python
def analyze(data):
    return data.assign(rank=data["value"].rank(method="min", ascending=False))
```

Ask the connected agent to show you the two files and submit the reviewed source with MCP `save_method`. For the default single-table input, bind a measure to `value` and a dimension to `group` in the Recipe. In Web or MCP, save the Recipe to validate the plan and activate its version. Run that version from the agent and open the evidence in Web.

[Authoring guide](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/authoring.md) · [Project guide](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/method-projects.md) · [Create a Recipe](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/recipes.md) · [Python authoring workshop](https://github.com/IDK2-HC/decision-layer/tree/main/examples/methods/authoring)

## Current scope

**Alpha.** The current semantic provider is **Cube REST API**. The package includes Web, the MCP adapter and the sample assets. The local Docker demo includes an isolated Python worker. Shared deployments require their own application authentication, user identity and execution isolation settings.

Results depend on your metric definitions, data, and chosen analysis. Recorded execution makes those choices inspectable. See the [architecture and access boundaries](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ARCHITECTURE.md), [evaluation protocol](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/evaluation.md), and [pilot results](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/benchmark-pilot.md).

## Contribute

Useful contributions include reusable Methods, domain-specific Recipes, small public or synthetic examples, installation reports, and documentation improvements.

- [Report an issue or suggest a use case](https://github.com/IDK2-HC/decision-layer/issues)
- [Contribution guide](https://github.com/IDK2-HC/decision-layer/blob/main/CONTRIBUTING.md)
- [Development setup and checks](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/development.md)

## Support and license

For help connecting your data, developing analytical procedures, or integrating an agent, contact [support@idk2.co.kr](mailto:support@idk2.co.kr).

[Apache 2.0](https://github.com/IDK2-HC/decision-layer/blob/main/LICENSE) · [HEARTCOUNT Decision Layer](https://www.heartcount.io/en/technology/decision-layer)
