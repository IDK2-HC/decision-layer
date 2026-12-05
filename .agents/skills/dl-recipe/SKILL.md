---
name: dl-recipe
description: Compose, validate, and activate a Decision Layer Recipe through MCP, or preview a saved version.
---

Use the signed-in team, visible Cube catalog, and installed Method versions. Search with `find_recipes`. Read the active version with `get_recipe(name=...)` before updating. For a procedure based on a Run, use `get_recipe(from_run=...)` to obtain a candidate and review its recorded scope and selection rules.

Use `authoring: natural` for a natural-language pipeline. Specify each step's purpose, exact `@cube.member` names, period rules, and the earlier evidence it consumes. Show the proposed changes before saving. When the user authorizes activation, submit the definition with `save_recipe(recipe=..., base_version=...)`. Use the active version for updates and omit it for a new Recipe. Apply any server diagnostics to the relevant step.

If the user requests a test, call `preview_recipe` with the exact saved version and approved dates. Follow that Run with `get_run`. If a Skill waits, read its saved guide and use `run_skill_query` and `finish_skill_step` with the inherited scope. Check the results, handoffs, and query evidence. Use `start_analysis` with the saved Recipe for ordinary analysis.
