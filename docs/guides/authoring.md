# Write a Method and Recipe

Connect [Cube](cube.md) and sign in to the intended team. Use a Skill Method when observed evidence and written instructions are enough. Add a plain Python function when the calculation needs explicit code.

## Author the Method

Write a SKILL.md with the procedure and evidence needed to support its result. For a Python Method, add `method.py` with an ordinary `analyze(data)` function. The default single-table contract supplies a DataFrame with a `value` measure and an optional `group` dimension. For `analyze(current, previous)`, declare two named tables in [the Python input contract](../reference/method-contract.md). Name their columns by code alias and choose their semantic kinds and period roles. In the Recipe, bind those roles to the actual Cube members and dates. A function can return a table or a scalar. The team must review Python source before registration checking and publication.

In Codex, use `save_method` with `authoring: plain`, Python `content`, and `skill_markdown`. Pass the current `base_version` on updates. Declare multiple tables in `data_inputs` by argument name. Submit a standalone Skill as Markdown content and declare reusable query result keys in its frontmatter. After review, saving validates and activates the new immutable version. [Method API reference](../reference/method-contract.md)

## Compose and validate the Recipe

1. Create a team Recipe and select each Method in order. Write the purpose and choose exact members with the `@` menu. State how a later step uses a verified result.
2. Save the Recipe. The server validates the plan against visible metadata and activates a new immutable version. Fix diagnostics at the identified step.
3. Use **Check execution plan** in Web to inspect resolved inputs and handoffs. When you want to query data, run the saved Recipe through a connected AI client.

In Codex, use `save_recipe` to compile and activate the definition. Pass the active `base_version` on updates. Use `preview_recipe` with a saved version and dates when you want to inspect a test Run. Read [Runs and evidence](runs.md) to inspect actual inputs.

Use [Connect an AI client](mcp.md) for setup. For compatible file-authored projects use [Project files](method-projects.md).
