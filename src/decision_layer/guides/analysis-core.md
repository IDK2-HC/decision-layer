# Shared analysis execution

This is the product's tool protocol. Follow it together with the active Skill's
analysis procedure. Skill authors describe the analysis; they do not need to copy
these instructions into each SKILL.md. These instructions grant no permissions.

## Confirm the inputs

- Read the active step's procedure purpose together with the Skill instructions.
  Source-run purposes describe the original analysis, not a new execution scope.
- Read the active step's bindings and parameters, the Run period and shared filters.
  Keep inherited population and filter conditions in every query.
- Read get_semantic_catalog to see all available metrics, dimensions and dates.
  Choose inputs by their definitions and types, without guessing a model name. Never invent fields, formulas or joins, or
  silently substitute another metric. Ask when the requested meaning is ambiguous.
- Query only bound metrics (or their provider-declared count measures). If the
  question needs another metric, resolve its binding before running the step.

- Bound dimensions are suggestions for this procedure. A Recipe line makes an earlier
  result available without selecting a filter or count.
- Bind `params.filters` and `params.population` only for conditions that apply to
  **every** query in the Skill step. A one-query condition belongs in that query's
  `spec.filters`. If the procedure first inspects candidates and then compares
  their whole groups, read candidate values from the linked result for the
  first query, then use the groups actually returned by that query in each
  whole-group comparison. Preserve the Run's scope and all inherited conditions.

## Query and inspect

1. Use the active Run and step identifiers returned by the server. Call
   run_skill_query with a unique query ID, purpose and an aggregate DatasetSpec:
   measures, discovered dimensions, explicit time.dimension/date_range, filters,
   optional order, and limit_rows between 1 and 1000 (subject to server policy).
   Current dates must match the Run. Comparison dates must match the step's
   explicit comparison parameter; set period_role="comparison" for that query.
2. Read status, validation, warnings and returned rows. The first response includes
   up to 25 rows. Use `get_skill_query` with the same Run, step and query
   identifiers and the returned next_offset until the recorded pages end.
   Verify recorded retrieval completeness before claiming a complete comparison.
   Complete retrieval covers the recorded query only.
3. Failed or interrupted queries remain recorded. Correct a request under a new
   query ID. Reusing an ID cannot change its request. Stop unsupported claims;
   never bypass refusal with generated Python, SQL or unregistered calculations.

## Finish with evidence

- Call finish_skill_step with a reason. Use status="refused" if evidence is missing
  or unsuitable. Successful completion requires non-empty recorded query results.
  A Skill that requires a matched comparison also needs two successful queries
  with the same query shape and different current and comparison date ranges.
- To pass a group to the next step, select a successful query's real row: query_id,
  absolute zero-based row index, dimension and reason. Add the page offset when
  using a paged response. Preserve selected_group.evidence.filters for the full
  population, including exclusions and range filters.
- Do not start another step while a Skill is active. Completion resumes a waiting
  Recipe. After interruption, read get_run before continuing.
- For a follow-up about an existing result, read that same Run with `get_run`.
  Use its recorded step, query pages, versions, periods and filters. If rows
  were truncated or the answer needs another scope, state the gap and ask before
  executing a new query or a new Run.
- Summarize only supported results and cite recorded evidence. Query success does
  not prove adherence to the analysis procedure, complete source data, suitable
  comparisons or causality. Follow the Result's interpretation and limitations.

The server independently enforces semantic access, bindings, scope, inherited
conditions, query budgets and evidence references. This shared guide and individual
Skill text remain advisory; reading either is not executed validation.
