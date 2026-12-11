---
name: dl-method
description: Create, update, or archive a reusable Decision Layer Python or Skill Method through MCP.
---

If the team, purpose or inputs are unspecified or ambiguous, use `get_my_permissions` to check accessible Spaces and ask two or three plain-language questions about the comparison, inputs, period and expected output. Check reuse using `find_recipes`, `list_methods` and `get_method`. Read `get_method(name="authoring")` for the standard procedure. For an update, read `get_method(name=..., source=true)` and use the current version as `base_version`. If an earlier working draft is present, inspect it and pass its `revision` only when the user intends to replace it. For a new Method, use a stable `namespace.name` and a null `base_version`.

Write one `SKILL.md` describing the procedure, evidence, outputs and when it stops. Reuse a compatible Method when available.

## Choosing Skill or Python

- Use `SKILL.md` for adaptive multi-query investigations, candidate choices and synthesis grounded in recorded Cube queries.
- Use Python with `SKILL.md` for deterministic rankings, rates and policy decisions or statistical tests. The Run records the exact source and its SHA-256. Pass parameters for dates and groups. Isolated Python receives governed input tables and has no direct database or network access.
- Use an existing Method for a simple lookup and a Recipe for an ordered combination of existing Methods. For an AI-authored Recipe, first get explicit approval of the reuse plan, which new Methods are necessary and the proposed implementation for each. Wait for approval before designing or writing new Methods.

## Required Cube fields

Check `get_semantic_catalog` for every required measure, dimension, date field and join. Stop if any are missing. List the target Cube, missing definition and business reason, without substituting a metric, inventing a reference or guessing SQL. Give a copyable request to the semantic model maintainer with the target Cube, missing definition and business reason. Recheck the catalog before resuming authoring.

- Skill Method uses `implementation: skill` and the standalone `SKILL.md` as `content`. Declare verified tables consumed by later steps in the file's frontmatter `outputs`.
- Python Method uses `implementation: python`, `authoring: plain`, `method.py` as `content`, and `SKILL.md` as `skill_markdown`. Define an ordinary `analyze(data, ...)`. Declare custom input tables in `SKILL.md` frontmatter under `data_inputs`, keyed by the required function arguments. Use the Recipe to bind Cube members.

For a reusable input with verified semantic requirements, declare a version 1 `input_contract` on the role and use the catalog's exact `meta.concept` and `meta.unit` values. Let the Recipe choose a visible member. Use `allowed_refs` with `fixed_reason` when the calculation requires a particular definition. Declare a governed query table's grain, keys and applicable time granularity under its `data_inputs` contract. Use a typed `result_inputs` table only when the preceding Method declares that port and its semantic columns. A filter transfer narrows a separate catalog query. A full table transfer uses the recorded rows from the same execution. Ask for a missing mapping or catalog definition before running. Show the exact source, definition, period, grain, keys and handoff in the technical review.

Show the full proposed `SKILL.md` and any `method.py` and its analytical assumptions. If authoring a Recipe, include exact `@Cube` references and the explicit connections between steps in this separate second review. Wait for explicit approval before using `save_method` or `save_recipe`. Pass verified `required_semantic_refs`. Set `method.reviewed=true` only for the exact approved Python source. Pass the current `method.base_version` or Recipe `base_version` when revising, and re-read the current version after a conflict.

After saving a compiled Recipe, run one sample QA on a confirmed period using `preview_recipe` or `start_analysis`. Finish interactive Skill steps using `run_skill_query` and `finish_skill_step`, then `complete_run` and verify with `get_run`. When results fail QA, inspect the failing step, warnings and diagnostics with `get_run`. Use `get_skill_query` for recorded Skill query details and the Web Run query panel for compiled SQL. Explain the fix and show the exact source diff for Method changes. Obtain explicit approval, save with the current base version, and re-run QA until the Run completes with the expected result or a specific blocker remains. Return the Method version and clickable Method, Recipe and Run links as applicable.

Archive only on explicit request, with `archive_method` and the current version.
