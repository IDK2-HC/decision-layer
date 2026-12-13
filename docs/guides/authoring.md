# Write a Method and Recipe

Connect [Cube](cube.md) and sign in to the intended team. Use a Skill Method when observed evidence and written instructions are enough. Add a plain Python function when the calculation needs explicit code.

## Check an authoring proposal before saving

If the connected MCP server lists `check_authoring`, include the complete unpublished Method sources, the proposed Recipe and its active base version in one request. The server checks visible catalog definitions and compiles the proposed steps in a temporary registry. This reads catalog metadata without importing Python, querying business data, making a Run, or saving anything. Treat syntax and contract checks as separate from sample execution.

Show the returned Markdown once: flow, step summary table, and the final question. Request `format: text` for a client without Mermaid. If a decision is missing or the proposal is blocked, resolve the reported issue before making another check. Do not ask to save.

After the user confirms the flow, use `phase: before_save` on the exact copy. Show its contents only when requested, using `source` and `expected_review_sha256` from that check. On explicit approval, call the normal `save_method` tools in `publication_order` using the checked definition and catalog evidence. Then call `save_recipe` with the exact checked Recipe, active base, `expected_plan_fingerprint`, and `catalog_review` when returned. For Python set `reviewed: true` only when approved. Each publication is immutable. After a timeout or partial success recheck the same bundle, leave entries reported as published in place, and resume with the remaining entries. Recheck and obtain approval again if the review digest changed. Execute a sample only when separately authorized.

If the tool is absent, use the existing registered-Method flow. The Web editor can check a Recipe with installed Methods, and the older MCP version can save an approved Method or Recipe via their ordinary tools. It cannot check unpublished Methods and a Recipe together.

## Author the Method

Write a SKILL.md with the procedure and evidence needed to support its result. For a Python Method, add `method.py` with an ordinary `analyze(data)` function. The default single-table contract supplies a DataFrame with a `value` measure and an optional `group` dimension. For `analyze(current, previous)`, declare two named tables in [the Python input contract](../reference/method-contract.md). Name their columns by code alias and choose their semantic kinds and period roles. In the Recipe, bind those roles to the actual Cube members and dates. A function can return a table or a scalar. The team must review Python source before registration checking and publication.

In Codex, use `save_method` with `authoring: plain`, Python `content`, and `skill_markdown`. Pass the current `base_version` on updates. Declare multiple tables in `data_inputs` by argument name. Submit a standalone Skill as Markdown content and declare reusable query result keys in its frontmatter. After review, saving validates and activates the new immutable version. [Method API reference](../reference/method-contract.md)

## Compose and validate the Recipe

1. Create a team Recipe and select each Method in order. Write the purpose and choose exact members with the `@` menu. State how a later step uses a verified result.
2. Save the Recipe. The server validates the plan against visible metadata and activates a new immutable version. Fix diagnostics at the identified step.
3. Use **Check execution plan** in Web to inspect resolved inputs and handoffs. When you want to query data, run the saved Recipe through a connected AI client.

In Codex, use `save_recipe` to compile and activate the definition. Pass the active `base_version` on updates. Use `preview_recipe` with a saved version and dates when you want to inspect a test Run. Read [Runs and evidence](runs.md) to inspect actual inputs.

Use [Connect an AI client](mcp.md) for setup. For compatible file-authored projects use [Project files](method-projects.md).
