# Code structure

Decision Layer binds reviewed analytical procedures to Cube's governed data
and retains the inputs, queries, checks and results in versioned Run evidence.

| Layer | Responsibility |
| --- | --- |
| `semantic/` and `sources/` | Cube catalog, credentials, source configuration and compiled queries |
| `methods/` and `starters/` | Method registration, input validation, isolated Python execution and built-in definitions |
| `recipes/` | Bindings, plan compilation and immutable Recipe versions |
| `runs/` | Scope, execution, evidence, access policy and storage |
| `api/`, `mcp/` and `console.py` | Common service contracts, authenticated MCP execution and the installed Web console |
| `project.py`, `project_scaffold.py` and `demo/` | File-based projects, CLI scaffolding and the installed sample |

Python paths are relative to `src/decision_layer/`. Web sources live in `web/`.
See [Development and tests](guides/development.md) for contributor setup.

## Authoring and execution

```text
Web / REST   →  save, compile, inspect
AI client    →  authenticated MCP   →  Run engine
                                         ↓
                   scope, permission, query-attempt recording
                                         ↓
                                        Cube
                                         ↓
          direct query, Skill query or isolated Python calculation
                                         ↓
                                stored Run evidence
```

Web and MCP share the same Recipe compiler and storage. Saves validate and
activate a version without a separate publish step. Planning uses semantic
metadata. A Web origin label or bearer token for the public HTTP API does not
grant the private MCP execution capability.

A Skill is defined in `SKILL.md`. A Python Method adds an ordinary `analyze(...)`
function in `method.py`. The existing Method manifest describes optional input
roles, types, grain and outputs. Cube bindings and query checks run before the
worker receives its bounded data. The calculation has no provider credentials
or network access. Query Skills run through tools in the connected AI client.
Skill prose and a caller-authored conclusion remain distinct from executed
checks and recorded evidence.

## Versions and evidence

Method and Recipe versions are pinned for execution. Runs retain source,
bindings, selections, queries and results as they were used. Old executions
remain readable if a Method version is no longer installed. Revising a
conclusion preserves its history and does not rerun the analysis.

Each query attempt is recorded, including failures. Entity queries validate
the returned grain. Retrieving all returned rows does not establish upstream
ingestion completeness or a common warehouse snapshot. The server validates
structured evidence references and execution results. A recorded conclusion
can still contain caller-authored interpretation.

## Packaging

The wheel includes the API, Web bundle, MCP entry point, built-in Methods and
demo assets. `decision-layer demo` starts Cube, PostgreSQL and the isolated
worker through Docker Compose and registers the tutorial Recipe. The demo
starts with no Runs. Shared deployments configure their own application
identity, source permissions and worker isolation.

See the [current decisions](https://github.com/IDK2-HC/decision-layer/blob/main/docs/DECISIONS.md)
and [product context](https://github.com/IDK2-HC/decision-layer/blob/main/docs/PRODUCT_CONTEXT.md).
