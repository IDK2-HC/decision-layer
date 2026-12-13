---
name: dl-recipe
description: Create a Decision Layer Recipe draft from an analysis Run or a recurring business question using published Methods. Use when asked to save or compose a reusable DL analysis procedure.
---

Use the signed-in Decision Layer MCP connection. Read `get_my_permissions`, `get_method(name="authoring")`, and the relevant catalog and Methods. For a completed Run, `get_recipe(from_run=...)` returns a candidate without saving. Bind exact fields and intended periods. Link earlier results only where a later step actually reads them.

If `check_authoring` is advertised, send the full candidate Recipe and all unpublished Methods together. For an ordinary valid review, use the tool's one Markdown text result verbatim as your entire final answer. The result includes the flow, step table and only question. Add nothing before or after it. Use its plain text format for hosts without Mermaid. Before requesting publication run `phase: before_save`; for an explicit source request display only the authorized files from the exact checked copy. After explicit approval publish Methods in the checked order, then `save_recipe` with the checked Recipe, base version, plan fingerprint and any returned catalog review. A failed or partial write calls for an exact recheck before resuming.

On an older server use established tools only. Web can check a Recipe using installed Methods. MCP `save_recipe` compiles and publishes after approval. An already registered draft can use `preview_recipe(draft=..., scope=...)` with confirmed dates. It creates an actual test Run, so obtain execution approval. Follow pending query Skill steps and use the recorded checks, results and Run link. Keep approval to run separate from approval to publish.
