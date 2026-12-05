# Method projects

Create a project to keep Methods and Recipes in source control.

```bash
decision-layer init my_team
cd my_team
decision-layer new python rank
decision-layer check
decision-layer test
```

A Python Method directory contains `SKILL.md` and `method.py`. A Skill uses
only `SKILL.md`. `decision-layer.yaml` identifies the project, and `recipes/`
contains its reusable procedures. Start with the [Python example](../tutorials/write-your-method.md)
and add a [Recipe](authoring.md) for a governed run.

Installed project sources and server-managed Method versions are separate.
Review source before updating a managed version through MCP. Existing project
files remain in place when the package is upgraded.
