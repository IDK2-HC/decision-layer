# Architecture decisions

This index describes the current public contract. Earlier decisions remain in
the [historical revision](https://github.com/IDK2-HC/decision-layer/blob/60d01ffbaf68c53b2f59ff41d0239a068ad19fe4/docs/DECISIONS.md).

## ADR-096 — Initial product supports Cube only

Cube is the active semantic provider. The public factory refuses unsupported
connections before querying. Old source settings, provider identifiers and Run
evidence remain readable. The inactive dbt execution adapter is removed.

## ADR-098 — Agent-executed Skill steps inside mixed Recipes

A query Skill receives the current scope through MCP and records its queries
with the active step. Recorded, observed values can be selected and passed
to later steps. A refused step cannot export results. The engine waits for the
Agent to finish a query Skill.

## ADR-116 — User-owned starter definitions and local calculation tests

The package and CLI scaffold use the same four starter definitions. A package
upgrade does not overwrite user-authored project files. Contributors can test
calculation functions with local fixtures.

## ADR-121 — Separate analysis procedures from the shared tool protocol

The Method guide describes the analytical judgment. The MCP protocol and
authorization rules govern execution. A Run records the applicable versions.
Narration and actual query or calculation evidence are separately identified.

## ADR-125 — Install the standard product with one package

The wheel includes the Web console, MCP adapter, built-in Methods and one demo.
The demo is installed outside the repository and uses its packaged Compose,
Cube and data-loading resources. Clean wheel checks cover the real local Cube
and authenticated MCP. Contributor fixtures also check tied selections and
historical Run evidence.

## ADR-126 — Record bounded query exhaustion without claiming source completeness

A Method can require complete retrieval of a bounded query. Cube records this
as verified only when evidence meets the retrieval contract. It does not
certify ingestion completeness, metric meaning or snapshot consistency.

## ADR-128 — Remove the hidden compatibility catalog

Each bundled version is executable only while installed. Sources and evidence
from earlier versions remain inspectable in stored Runs. A Recipe pinned to
an unavailable Method version needs an explicit version change.

## ADR-145 — Remove shared interpretation classification

Checks are Method- or execution-specific. Goals can cite recorded results and
declared capabilities. A linked step does not certify the truth of a
caller-authored conclusion.

## ADR-174 — Run execution is granted by the MCP transport

Web authors and compiles Recipes and inspects evidence. Saving a valid Recipe
activates it immediately. Only authenticated MCP calls can start or advance
server-side execution. Run provenance does not grant execution privileges.
The isolated worker receives bounded inputs and returns the calculation result
through the same execution engine.

## ADR-175 — One file-based Method authoring contract

A Python Method is `SKILL.md` plus `method.py` with an ordinary `analyze(...)`
function. Skill Methods use `SKILL.md` alone. Optional Python input declarations
compile to the existing internal manifest, so both bundled statistical
Methods and new projects use the same contract. Execution continues to enforce
query scope, grain and isolation.

The old public Python registration SDK is retired. Internal query and storage
models and recorded Method versions are preserved. The MCP interface exposes
the 20 standard tools. Shared Web services and stored evidence remain available.
