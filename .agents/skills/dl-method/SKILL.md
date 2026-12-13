---
name: dl-method
description: Draft one reusable Decision Layer analysis Method as a Cube-querying SKILL.md or a Python calculation. Use when asked to create or extract a DL Method for reuse.
---

Use the signed-in Decision Layer MCP connection. Check `get_my_permissions`, `list_methods`, and `get_method(name="authoring")`. Verify fields and dates with `get_semantic_catalog`. Reuse an installed Method when it fits.

Use a query Skill for governed queries and interpretation. Use plain Python with a full `SKILL.md` and governed `data_inputs` for calculations. Keep team-specific decisions in the Recipe. Comparable period readings use the same filter and grouping contract.

When the connection advertises `check_authoring`, check all complete sources and any new Recipe together before showing the flow. For an ordinary valid review, use the tool's one Markdown text result verbatim as your entire final answer. Add no introduction, explanation, identifiers or questions. After flow confirmation use `phase: before_save`. For an explicit source request, verify the review digest and display only the requested files. On explicit approval save the exact Method with the returned source/catalog checks, current base version and required refs. Set `reviewed: true` only for approved Python. Recheck partial publication and resume from the first unpublished item.

If the tool is absent, use the installed guide and review the complete source and assumptions before the normal `save_method`. A Python registration check runs during authorized publication. Share the exact version or blocking permission. Request separate approval before testing with a data Run.
