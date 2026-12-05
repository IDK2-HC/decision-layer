# Product context

Decision Layer makes analytical procedures reusable above a governed semantic layer. The semantic provider owns metric definitions, joins, grain and access. Decision Layer owns the procedure, checks and execution evidence.

| Object | Responsibility |
| --- | --- |
| Method | Reusable analysis guidance or calculation. A Skill uses `SKILL.md`. A Python Method adds an ordinary `analyze(...)` in `method.py`. |
| Recipe | Versioned sequence of Methods, semantic bindings and rules for handing results to later steps. |
| Run | Recorded question, versions, query attempts, bindings, results, checks and conclusions. |

## Product boundaries

- Cube REST is the supported semantic provider.
- Web and REST support authoring, plan validation and evidence review. A valid Recipe save activates the version immediately. Only authenticated MCP calls can start or advance server-side Runs.
- The MCP interface exposes 20 tools. Agents use the registered Methods and caller-visible catalog. Decisions about dates and selections remain part of the Run.
- Python receives bounded data through an isolated worker. Its input roles bind to governed semantic objects. A query Skill can only ground its result in the queries recorded for its step.
- Keep metric calculations and aggregation in Cube when possible. Materialize only the grain and columns required for statistical work.
- A successful query does not prove data completeness or analytical validity. Conclusions must distinguish description, association and causation.

## Default Methods and demo

The four default Methods are `analysis.metric_lookup`, `analysis.drilldown`,
`stats.regression_adjustment` and `stats.binary_matching`. The packaged demo adds four
campaign Methods and the Complete Journey campaign Recipe. OLS and matching in this
product report association without establishing causal identification.

The product focuses on reusable analytical procedures rather than BI dashboards,
notebooks, semantic-model editing, generic scheduling or unrestricted agents.

See the [architecture](ARCHITECTURE.md), [current decisions](DECISIONS.md) and
[authoring workflow](guides/authoring.md).
