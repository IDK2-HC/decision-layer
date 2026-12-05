# Python Method input contract

The [single-table example](../tutorials/write-your-method.md) uses the default
`value` measure and optional `group` dimension. Declare `data_inputs` in the
Python Method's `SKILL.md` only when it needs named tables or columns.

```yaml
---
name: analysis.weekly_change
version: 1.0.0
description: Compare two weekly revenue totals.
data_inputs:
  current:
    columns:
      revenue: {kind: measure, data_type: number}
    period_parameter: current_week
  previous:
    columns:
      revenue: {kind: measure, data_type: number}
    period_parameter: previous_week
---
```

```python
def analyze(current, previous):
    return {"value": float(current.revenue.sum() - previous.revenue.sum())}
```

Table names match required Python arguments. Column aliases are the names in
each DataFrame. The Recipe binds those roles to actual Cube members and query
periods. Optional scalar calculation arguments have ordinary Python defaults.

For observational data, declare one column with `kind: entity` and set the
table's `entity` to that alias. The provider must support entity queries.
Use `minimum_rows` or `require_complete` when the calculation depends on
a minimum sample or complete query retrieval.

Return a DataFrame, JSON rows or an estimate. A numeric `value` in a JSON
object becomes an estimate and accompanying fields remain inspectable.
Use the [starter implementations](https://github.com/IDK2-HC/decision-layer/tree/main/src/decision_layer/starters/methods)
to see the full OLS and matching input declarations and data checks.
