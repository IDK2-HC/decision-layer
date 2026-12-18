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

Authenticated MCP may compile and trial an unsaved pipeline of registered
Methods on confirmed dates. A first save may link a completed, caller-owned
draft trial in the Recipe audit history after matching the compiled plan and
recorded scope and checking every step and required validation. Linking
evidence does not execute another Run. Web and direct REST still cannot execute.

## ADR-175 — One file-based Method authoring contract

A Python Method is `SKILL.md` plus `method.py` with an ordinary `analyze(...)`
function. Skill Methods use `SKILL.md` alone. Optional Python input declarations
compile to the existing internal manifest, so both bundled statistical
Methods and new projects use the same contract. Execution continues to enforce
query scope, grain and isolation.

The old public Python registration SDK is retired. Internal query and storage
models and recorded Method versions are preserved. The MCP interface exposes
the 21 standard tools. Shared Web services and stored evidence remain available.

## ADR-176 — Required inventory coverage checks are scoped to a target

A pinned pipeline can opt in to the `inventory.coverage.v1` validator using
a named table-producing Python step, two key columns, an unverified-location
count column and a mapping from declared goals to product and warehouse pairs.
Subsequent steps name their configured goals and run from the saved inputs.

A single observed row with count zero passes. Positive counts or a check that
did not run block the assigned goal. Missing, duplicated or unknown row
evidence is inconclusive. The engine skips steps for affected goals before
querying and continues separate passing goals. Direct step requests cannot
change the pinned pipeline. Completion and revision enforce those decisions
and require recorded evidence from the same goal.

`get_run` and `complete_run` expose the same performed and unverified checks
derived from stored execution records. These checks attest to the recorded
scope. Chat responses remain the responsibility of the connected client.

## ADR-179 — Input contracts can require governed semantics and evidence

Method authors may opt in to versioned role and table input contracts for
provider-declared concept and unit, exact references with a reason, and table
grain and keys. Compilation checks the caller's catalog and declared wiring.
Execution rechecks bindings and validates recorded table inputs against the
producer, result port and current invocation before calling the consumer.
Existing Method definitions omit unset contracts when serialized, preserving
their manifest signatures and existing Recipe and Run snapshot fingerprints.

Python input tables can bind their own scalar date field using `date_role`.
That field controls the query time scope independently of a time bucket.
Paired row retrieval can opt into named model, lookup and row roles and
check that a verified earlier result is used in the same Recipe invocation.
Existing date resolution and legacy registered pair inputs retain their paths.

## Read-only authoring checks

A bundle check compiles proposed Methods and a pipeline in a request-local registry. It reads the caller-visible catalog and checks base versions. It creates no persistent draft, registration, execution or data query. Python preparation uses static source declarations before any approved registration check can import it.

Publishing uses the existing immutable Method and Recipe writers. Optional reviewed digests detect drift from the exact source and dependency-scoped catalog metadata. A checked digest records technical evidence. The user grants publication consent separately. After partial publication, the client checks the same bundle again and resumes from the first unpublished version. Publication and sampling remain separate operations.

## Recorded table handoffs for derived results

A required table parameter may opt into `recorded_result` and declare a result
port. Compilation links the exact earlier port. Execution requires a
successful producer in the same Recipe invocation and the exact stored table,
including a completely empty result. The consumer owns its calculation's
shape and business checks. Use a semantic result input contract when the
column concepts, units, or grain also need engine validation.

A query Skill can opt into one fixed dataset. Its declared field order, bound
dates, inherited filters and row limit are checked before any provider read and
again before completion. The Skill must have one completely retrieved table
and export every observed key when its output declares keys. Query retries
with the same ID reuse the recorded attempt.


## Direct Cube aggregate Runs

Each authenticated MCP call can request one bounded aggregate with explicit dates and
caller-visible Cube fields. The Run engine uses the same query context and
provider checks as other executions. It saves the request and result in the
Run document and reuses the query-attempt and SQL evidence. The owner can append
ordered queries using the same Run ID. Dates and filters belong to each query.
Completion can record a difference and percent change computed from persisted
cells, plus a caller conclusion. The conclusion closes the Run to further
queries. Older single-query Runs load as one-entry histories.
A direct Run has
no Method or Recipe dependency. Restricted MCP Method profiles do not expose
this tool, and direct HTTP and Web calls cannot execute it.
