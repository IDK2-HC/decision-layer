---
name: dl-method
description: Create, update, or archive a reusable Decision Layer Python or Skill Method through MCP.
---

Read `get_my_permissions`, `list_methods` and `get_method(name="authoring")`. For an update, read `get_method(name=..., source=true)` and use the current version as `base_version`. If an earlier working draft is present, inspect it and pass its `revision` only when the user intends to replace it. For a new Method, use a stable `namespace.name` and a null `base_version`.

Write one `SKILL.md` describing the procedure, evidence, outputs and when it stops. Reuse a compatible Method when available.

- Skill Method uses `implementation: skill` and the standalone `SKILL.md` as `content`. Declare verified tables consumed by later steps in the file's frontmatter `outputs`.
- Python Method uses `implementation: python`, `authoring: plain`, `method.py` as `content`, and `SKILL.md` as `skill_markdown`. Define an ordinary `analyze(data, ...)`. Declare custom input tables in `SKILL.md` frontmatter under `data_inputs`, keyed by the required function arguments. Use the Recipe to bind Cube members.

When authorized to activate the change, use `save_method` with the next version and complete source. Set `reviewed: true` only after an authorized user has reviewed and approved the exact Python source. Handle validation feedback in the files and re-read after a version conflict. Return the Method name, version and link. Registration checks use fixtures and do not verify analysis results. Archive only on explicit request, with `archive_method` and the current version.
