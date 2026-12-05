# Author a Method and Recipe

Every Method has a `SKILL.md` describing the procedure, the evidence it needs, what it returns, and when to stop. Choose a Skill Method for guided querying or interpretation. Add `method.py` for a Python Method with a fixed calculation.

## Python Method

Managed Methods accept plain Python through save_method with `authoring: plain` and the guide in `skill_markdown`. The single-table path supplies a DataFrame with a `value` measure and an optional `group` dimension. The function may have scalar options with defaults.

```python
def analyze(data, descending=True):
    """Rank the observed values and preserve ties."""
    return data.assign(rank=data["value"].rank(method="min", ascending=not descending))
```

Use a number, dictionary, DataFrame, or list of row dictionaries as the result. Declare several governed input tables by their analyze argument names. Python receives the authorized data and options in an isolated worker. Use the separate SDK reference for existing `python_method` and `DataInput` sources.

## Skill Method

Describe what to query, compare, and pass on in `SKILL.md`. A query needs an execution plan that binds available measures, dimensions and scope. Interpretations and meeting summaries can cite completed steps. A guide is not itself evidence that a query or statistical check ran.

## Recipe

Write each step's purpose with exact `@cube.member` references. State which earlier result it uses and which reads inherit its filter. For example, use the selected product only to identify its part, then compare the entire part in two periods under the same shared scope.

Submit the natural Recipe with `save_recipe` after authorization. The server compiles it and activates an immutable version, or returns step diagnostics. Pass the active `base_version` when updating. Use `preview_recipe` on a saved version with known dates to inspect an optional test Run. Finish active Skills using their recorded Cube query tools. A Run records its actual date ranges, candidates, reasons, queries, and outputs.
