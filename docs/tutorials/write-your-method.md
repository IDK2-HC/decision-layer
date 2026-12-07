# Write a Python Method

Use `decision-layer new python rank` inside a project created with
`decision-layer init`. The new directory contains `SKILL.md`, `method.py` and
`test_method.py`. Install the project's test dependencies with
`python -m pip install -e '.[test]'`, then use `decision-layer test` to run the
included synthetic-data checks.

```yaml
---
name: my_team.rank
version: 1.0.0
description: Rank observed groups by a selected metric and retain ties.
---
```

Under the frontmatter, explain which result to inspect and when to stop.
In `method.py`, define the calculation:

```python
def analyze(data, descending=True):
    return data.assign(
        rank=data["value"].rank(method="min", ascending=not descending)
    )
```

The default table contains `value` and can include `group`. Test the function
directly with a small DataFrame. Run `decision-layer check` to validate the
project's files. To use the Method on governed data, connect an [MCP
client](../guides/mcp.md), review and save the source, and bind the Method in a
[Recipe](../guides/authoring.md).

Use the [input contract](../reference/method-contract.md) for multiple tables,
entity-grain data or named semantic roles.
