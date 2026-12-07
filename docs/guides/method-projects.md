# Method projects

Create a project to keep Methods and Recipes in source control.

```bash
decision-layer init my_team
cd my_team
python -m pip install -e '.[test]'
decision-layer new python rank
decision-layer check
decision-layer test
```

A Python Method directory contains `SKILL.md`, `method.py` and `test_method.py`.
The generated tests check descending and ascending ranks, ties, and unchanged
input data. Update the fixtures and expected results when you change the calculation.
A Skill uses
only `SKILL.md`. `decision-layer.yaml` identifies the project, and `recipes/`
contains its reusable procedures. Start with the [Python example](../tutorials/write-your-method.md)
and add a [Recipe](authoring.md) for a governed run.

Installed project sources and server-managed Method versions are separate.
Review source before updating a managed version through MCP. Existing project
files remain in place when the package is upgraded.
