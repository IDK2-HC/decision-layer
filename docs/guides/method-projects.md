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

## Query dates and validated row pairs

A Python input table can define `date_role` alongside its existing
`period_parameter`. Bind the role to a caller-visible time dimension in the
Recipe step. The binding controls which date filters the query. Set
`time_granularity` only when the table needs time buckets.

A paired row table can declare a `pair_input` in its companion Skill header
along with the required earlier-result table parameter and port. The
declaration names the input table, parameter, two keys, row key, measure, and
date lookup role. Bind the lookup role as a string dimension in the same model
as the other fields. The default lookup date encoding is `yyyymmdd`;
`iso_date` is also supported. Choose `omit_missing_second` explicitly when the
procedure can continue with the remaining verified pairs. The Run reports
each omission, and the server verifies complete retrieval for each retained pair.
