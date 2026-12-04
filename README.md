# HEARTCOUNT Decision Layer

**Give AI agents your team's analytical playbook.**

Decision Layer is an open-source framework for reusable analytics on top of a semantic layer. Define how your team investigates business questions, let AI agents run reviewed methods on fresh data, and inspect the queries, steps, and results behind each analysis.

[![PyPI](https://img.shields.io/pypi/v/decision-layer)](https://pypi.org/project/decision-layer/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](https://github.com/IDK2-HC/decision-layer/blob/main/pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://github.com/IDK2-HC/decision-layer/blob/main/LICENSE)

[Quickstart](#quickstart) · [Connect an AI agent](#connect-an-ai-agent) · [Add your own analysis](#add-your-own-analysis) · [Documentation](https://decision-layer-docs.vercel.app/) · [한국어](https://github.com/IDK2-HC/decision-layer/blob/main/README.ko.md)

## See what it does

Ask a connected AI agent:

> For February 2001 in the sample, find the department with the highest retailer receipts and show its receipts by store.

The investigation follows a reusable procedure:

```text
Query receipts by department
    → Select the leading department from the results
    → Query stores within that department
    → Review the results and supporting queries in a Run
```

Save the investigation as a **Recipe** and run it for another period. It queries the data again and selects the target from that period's results. Each execution has its own **Run**, so you can review what was selected and how the answer was calculated.

The bundled walkthrough demonstrates this with the public Complete Journey retail dataset. Its analysis dates use an artificial calendar. [Explore the sample and its data definitions →](https://github.com/IDK2-HC/decision-layer/tree/main/examples/complete-journey)

## Quickstart

You need **Python 3.11+** and **Docker running with Compose v2**. Start in an empty directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install decision-layer
decision-layer demo
```

On Windows PowerShell, activate the environment with `.\.venv\Scripts\Activate.ps1`.

The demo prepares PostgreSQL, Cube, sample data, and the Decision Layer admin UI. It executes a scripted walkthrough and saves its analysis records. No company data or LLM API key is needed for this walkthrough. The first startup downloads images and the dataset, so allow several minutes.

- **[Recipes](http://127.0.0.1:8000/ui/recipes):** inspect the saved analysis procedure.
- **[Runs](http://127.0.0.1:8000/ui/runs):** open the January and February analyses and inspect their results and queries.

Press `Ctrl+C` to stop. Run `decision-layer demo` from the same directory to restart with your data and records preserved.

[Full setup guide](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/quickstart.md) · [Use your own Cube connection](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/cube.md)

## Connect an AI agent

Use Claude Code, Codex, or another MCP client to ask your own questions. Model access is configured in your AI client.

Keep the demo running. In another terminal, activate the **same virtual environment**, then register the MCP adapter with your client.

<details>
<summary><strong>Claude Code</strong></summary>

```bash
claude mcp add --scope user \
  --env DL_API_URL=http://127.0.0.1:8000 \
  --env DL_WEB_URL=http://127.0.0.1:8000/ui \
  --transport stdio decision-layer -- "$(command -v decision-layer-mcp)"
```

</details>

<details>
<summary><strong>Codex</strong></summary>

```bash
codex mcp add decision-layer \
  --env DL_API_URL=http://127.0.0.1:8000 \
  --env DL_WEB_URL=http://127.0.0.1:8000/ui \
  -- "$(command -v decision-layer-mcp)"
```

</details>

Restart the AI client. Ask it to show the available metrics and analysis methods, then try the sample question above. Open the Run link in its answer to inspect the execution.

[Claude Desktop, connection settings, and troubleshooting →](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/mcp.md)

## Why use Decision Layer?

- **Put your team's analytical know-how to work.** Specify the metrics to examine, comparison periods, investigation steps, and rules for choosing what to inspect next.
- **Reuse reviewed Python calculations.** Register your existing analysis or model inference code as a Method. Agents select the inputs and call the registered implementation.
- **Make the analysis inspectable.** Runs retain the applied inputs, Method and Recipe versions, query attempts, results, and validation. Queries that fail remain part of the record.
- **Use the same analysis across interfaces.** Web, Python, REST, and MCP share the execution model. Your team can maintain one implementation for people, apps, and agents.

A semantic layer defines what a metric means and who can query it. Decision Layer adds how your team investigates it. Metric formulas, joins, and data-access rules stay in the semantic layer.

## How it works

```mermaid
flowchart LR
    A["AI agent / app"] <-->|"MCP or REST"| B["Decision Layer<br/>Methods · Recipes · Runs"]
    B <-->|"Governed queries"| C["Semantic layer<br/>Cube"]
    C <--> D["Your database / warehouse"]
```

| Building block | What it does |
| --- | --- |
| **Method** | One reusable calculation or analysis Skill. Python Methods perform calculations; Skill Methods guide an AI through recorded queries. |
| **Recipe** | A saved procedure that combines Methods, instructions, and explicit connections between steps. |
| **Run** | One execution: the question, applied inputs, steps, queries, results, and validation available for inspection. |

The starting library includes metric lookup and group-breakdown Skills, plus Python calculations for OLS regression and matching. Add the Methods your team needs, then combine them into Recipes. [Method guide →](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/methods.md)

Skills can supply analytical guidance, and Decision Layer can expose a saved Recipe as an executable tool. Query Skills use the shared execution path to check scope and permissions and record their actual queries.

## Add your own analysis

In another terminal, activate the same virtual environment and create a project for your team's definitions. The demo can keep running:

```bash
decision-layer init my_team
cd my_team
decision-layer new python rank_groups
```

Replace `methods/rank_groups/method.py` with a calculation and its data requirements:

```python
from decision_layer.methods import Column, DataInput, python_method


def rank_groups(data, descending=True):
    """Rank observed groups by a selected metric, retaining ties."""
    return data.assign(
        rank=data["value"].rank(method="min", ascending=not descending)
    )


METHOD = python_method(
    rank_groups,
    name="my_team.rank_groups",
    version="1.0.0",
    inputs={
        "data": DataInput(
            columns={
                "value": Column(source="measure"),
                "group": Column(source="dimension"),
            }
        )
    },
)
```

When using this Method, select a measure for `value` and a dimension for `group` from the connected semantic catalog. Decision Layer queries the governed data, calls your function, and records the execution.

```bash
decision-layer check
decision-layer list
```

The new project's Methods are separate from the demo. Start its server on another port so both can stay running:

```bash
decision-layer serve --reload --port 8001
```

Open [this project's admin UI](http://127.0.0.1:8001/ui/). To use it through MCP, update the client's `DL_API_URL` to `http://127.0.0.1:8001` and `DL_WEB_URL` to `http://127.0.0.1:8001/ui`. If you prefer the default port 8000, stop the demo before starting `decision-layer serve --reload`.

[Connect Cube](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/cube.md), then choose the Method in the admin UI or ask your connected agent to use it. Review and test changes to the function before using them in a recurring analysis.

Your project keeps editable definitions together:

```text
my_team/
├── decision-layer.yaml
├── methods/
│   ├── metric_lookup/SKILL.md
│   ├── drilldown/SKILL.md
│   └── rank_groups/method.py
└── recipes/
```

Keep these files in Git. Use **Register as Recipe** on a completed Run to save a procedure for reuse, or create a Recipe in the admin UI. Connect selected results to later steps explicitly when they should determine the next query.

[Project guide](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/method-projects.md) · [Create a Recipe](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/recipes.md) · [Python authoring workshop](https://github.com/IDK2-HC/decision-layer/tree/main/examples/methods/authoring)

## Current scope

**Alpha.** The current semantic provider is **Cube REST API**. The package includes the admin UI, MCP adapter, and starting Methods. Use it locally or in an isolated evaluation environment; a shared deployment needs separately configured and validated application authentication, user identity, and execution isolation.

Results depend on your metric definitions, data, and chosen analysis. Recorded execution makes those choices inspectable. See the [architecture and access boundaries](https://github.com/IDK2-HC/decision-layer/blob/main/docs/ARCHITECTURE.md), [evaluation protocol](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/evaluation.md), and [pilot results](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/benchmark-pilot.md).

## Contribute

Useful contributions include reusable Methods, domain-specific Recipes, small public or synthetic examples, installation reports, and documentation improvements.

- [Report an issue or suggest a use case](https://github.com/IDK2-HC/decision-layer/issues)
- [Contribution guide](https://github.com/IDK2-HC/decision-layer/blob/main/CONTRIBUTING.md)
- [Development setup and checks](https://github.com/IDK2-HC/decision-layer/blob/main/docs/guides/development.md)

## Support and license

For help connecting your data, developing analytical procedures, or integrating an agent, contact [support@idk2.co.kr](mailto:support@idk2.co.kr).

[Apache 2.0](https://github.com/IDK2-HC/decision-layer/blob/main/LICENSE) · [HEARTCOUNT Decision Layer](https://www.heartcount.io/en/technology/decision-layer)
