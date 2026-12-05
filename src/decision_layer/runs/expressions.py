"""`$` expressions in Recipe steps.

    $scope.primary_metric | $scope.related_metrics | $scope.preferred_dimensions
    $steps.<step id>.<path>        e.g. $steps.by_category.primary.data.next_candidates.0.drill_path

Paths walk the earlier step's Result as JSON (dict keys, list indexes). A path
that doesn't exist fails the step instead of silently running with nothing.
"""
from __future__ import annotations

from typing import Any
from pydantic import ValidationError

from ..core.errors import DecisionLayerError
from ..core.models import (
    Filter, NamedSelectionSource, Recipe, RecordedAgentSelection, Result, RuntimeInputSource, StepSelectionSource,
)
from ..i18n import _


class UnresolvedExpression(DecisionLayerError):
    code = "UNRESOLVED_EXPRESSION"
    http_status = 422


class AmbiguousSelection(UnresolvedExpression):
    code = "SELECTION_NEEDS_INPUT"


def resolve(value: Any, recipe: Recipe | None, results: dict[str, Result],
            inputs: dict[str, Any] | None = None, evidence: list[dict[str, Any]] | None = None,
            field: str = "", periods: dict[str, Any] | None = None,
            choices: dict[str, RecordedAgentSelection] | None = None) -> Any:
    """`periods` = {"resolution": run.scope_resolution, "scope": run.plan.scope} for `{source: period}`."""
    if isinstance(value, str) and value.startswith("$"):
        resolved = _lookup(value, recipe, results)
        if evidence is not None and value.startswith("$steps."):
            step_id, path = value.split(".", 2)[1:]
            evidence.append({"field": field, "source": {"source": "step", "step_id": step_id,
                             "output": path}, "resolved": resolved})
        return resolved
    if isinstance(value, list):
        out = []
        for i, item in enumerate(value):
            resolved = resolve(item, recipe, results, inputs, evidence, f"{field}[{i}]", periods, choices)
            # An earlier step's choice inside a condition list contributes its own conditions.
            if isinstance(item, dict) and (item.get("source") in ("rows", "selection") or item.get("source") == "step" and item.get("project") == "filters") and isinstance(resolved, list):
                out.extend(resolved)
            else:
                out.append(resolved)
        return out
    if isinstance(value, dict):
        if value.get("source") == "period":
            from ..recipes.periods import for_run
            try:
                resolved = for_run(str(value.get("expression", "")), (periods or {}).get("resolution") or {}, (periods or {}).get("scope") or {})
            except ValueError as e:
                raise UnresolvedExpression(str(e), field=field) from e
        elif value.get("source") == "rows":
            resolved = _rows(value, results, field)
        elif value.get("source") == "input":
            try:
                ref = RuntimeInputSource.model_validate(value)
            except ValidationError as e:
                raise UnresolvedExpression(_("Invalid runtime input reference."), field=field) from e
            if recipe is None or (ref.name not in recipe.inputs and ref.name not in recipe.periods) or ref.name not in (inputs or {}):
                raise UnresolvedExpression(_("A declared runtime input is missing."), field=field, input=ref.name)
            resolved = inputs[ref.name]
        elif value.get("source") in ("step", "selection"):
            named = None
            try:
                if value["source"] == "selection":
                    named = NamedSelectionSource.model_validate(value)
                    ref = recipe.selections.get(named.name) if recipe else None
                    recorded = (choices or {}).get(named.name)
                    if ref is None and recorded:
                        ref = StepSelectionSource(source="step", step_id=recorded.step_id, output=recorded.output,
                                                  select="agent", project="filters")
                    if ref is None or ref.project != "filters":
                        raise UnresolvedExpression(_("Choose a selection declared in the Recipe."), field=field)
                else:
                    ref = StepSelectionSource.model_validate(value)
            except ValidationError as e:
                raise UnresolvedExpression(_("Invalid previous-step selection reference."), field=field) from e
            result, output = complete_selection(ref, results.get(ref.step_id), field)
            choice = None
            if ref.select == "agent":
                choice = (choices or {}).get(named.name) if named else None
                if not choice or choice.step_id != ref.step_id or choice.output != ref.output:
                    raise UnresolvedExpression(_("This step needs a recorded choice from the ranked candidates."), field=field)
                groups = agent_candidates(output, choice.ranks, field)
                if groups != choice.candidates:
                    raise UnresolvedExpression(_("The recorded choice does not match the ranked candidates."), field=field)
            else:
                count = min(ref.count or 1, len(output.candidates))
                if len(output.candidates) > count and output.candidates[count - 1].score == output.candidates[count].score:
                    raise AmbiguousSelection(_("The leading groups are tied. Choose an explicit group before continuing."),
                                             field=field, step_id=ref.step_id,
                                             candidates=[item.model_dump(mode="json") for item in output.candidates if item.score == output.candidates[count - 1].score])
                groups = output.candidates[:count]
            candidate = groups[0]
            path = [condition.model_dump(mode="json") for condition in candidate.path]
            if ref.project == "filters":
                resolved = selection_filters(groups, field)
            else:
                resolved = path if ref.project == "path" else path[-1:] if ref.project == "condition" else path[:-1]
        else:
            return {k: resolve(v, recipe, results, inputs, evidence, f"{field}.{k}", periods, choices) for k, v in value.items()}
        if evidence is not None:
            entry = {"field": field, "source": value, "resolved": resolved}
            if value.get("source") in ("step", "selection"):
                entry["selection"] = {"rank_by": output.rank_by, "direction": output.direction,
                                      "score": candidate.score, "eligible_groups": len(output.candidates),
                                      "complete": output.complete, "method": result.provenance.method}
                entry["selection"]["selected_count"] = len(groups)
                if value["source"] == "selection":
                    entry["selection"].update(step_id=ref.step_id, output=ref.output)
                if choice:
                    entry["selection"].update(ranks=choice.ranks, reason=choice.reason)
            evidence.append(entry)
        return resolved
    return value


def complete_selection(ref: StepSelectionSource, result: Result | None, field: str):
    output = result.selections.get(ref.output) if result and result.status == "success" else None
    if output is None or not output.complete or not output.candidates:
        raise UnresolvedExpression(_("The earlier step has no complete eligible selection."), field=field,
                                   step_id=ref.step_id, output=ref.output)
    return result, output


def agent_candidates(output, ranks: list[int], field: str):
    if output.kind != "ranked_groups" or not ranks or ranks[-1] > len(output.candidates):
        raise UnresolvedExpression(_("Choose candidate ranks from the verified ranking."), field=field)
    return [output.candidates[rank - 1] for rank in ranks]


def selection_filters(groups, field: str) -> list[dict[str, Any]]:
    filters = [item.filters or [Filter(member=c.member, operator="equals", values=[c.value]) for c in item.path] for item in groups]
    prefix, leaf = filters[0][:-1], filters[0][-1]
    if any(items[:-1] != prefix or items[-1].member != leaf.member or items[-1].operator != "equals" or len(items[-1].values) != 1 for items in filters):
        raise UnresolvedExpression(_("Selected groups do not share one filter context."), field=field)
    return [item.model_dump(mode="json") for item in prefix] + [{
        "member": leaf.member, "operator": "equals", "values": [items[-1].values[0] for items in filters],
    }]


def is_dynamic(value: Any) -> bool:
    if isinstance(value, str):
        return value.startswith("$")
    if isinstance(value, dict):
        return value.get("source") in ("step", "rows", "input", "period", "selection") or any(is_dynamic(v) for v in value.values())
    return isinstance(value, list) and any(is_dynamic(v) for v in value)


def _rows(value: dict, results: dict[str, Result], field: str) -> list[dict]:
    from ..core.ids import is_semantic_ref
    from ..core.models import StepRowsSource
    try:
        ref = StepRowsSource.model_validate(value)
    except ValidationError as e:
        raise UnresolvedExpression(_("Invalid reference to earlier result rows."), field=field) from e
    result = results.get(ref.step_id)
    table = result.primary if result and result.status == "success" else None
    if table is None or not isinstance(table.data, list):
        raise UnresolvedExpression(_("Step {step} has no result table to read.", step=ref.step_id), field=field, step_id=ref.step_id)
    rows = [row for row in table.data if isinstance(row, dict) and (ref.query is None or row.get("query") == ref.query)]
    member = next((column.ref for column in table.columns if column.name == ref.column), None)
    if member is None and is_semantic_ref(ref.column) and any(ref.column in row for row in rows):
        member = ref.column  # Skill query rows are keyed by their semantic refs
    if member is None:
        raise UnresolvedExpression(_("Column {column} of step {step} is not linked to a data field, so it cannot become a condition.",
                                     column=ref.column, step=ref.step_id), field=field)
    picked = rows[:ref.top] if ref.top else [rows[index] for index in ref.rows if index < len(rows)]
    if not picked or (ref.rows and len(picked) != len(ref.rows)):
        raise UnresolvedExpression(_("Step {step} did not return the rows this step reads.", step=ref.step_id), field=field)
    values = list(dict.fromkeys(row.get(ref.column) for row in picked))
    if any(item is None or isinstance(item, (dict, list)) for item in values):
        raise UnresolvedExpression(_("A chosen row has no value in {column}.", column=ref.column), field=field)
    return [{"member": member, "operator": "equals", "values": values}]


def _lookup(expr: str, recipe: Recipe | None, results: dict[str, Result]) -> Any:
    head, *path = expr[1:].split(".")
    if head == "scope":
        if recipe is None:
            raise UnresolvedExpression(_("{expr}: there is no scope outside a Recipe", expr=expr))
        node: Any = recipe.semantic_scope.model_dump(mode="json")
    elif head == "steps" and path:
        step_id, *path = path
        if step_id not in results:
            raise UnresolvedExpression(_("{expr}: no result from earlier step '{step_id}'", expr=expr, step_id=step_id), available=sorted(results))
        node = results[step_id].model_dump(mode="json")
    else:
        raise UnresolvedExpression(_("{expr}: expected $scope.… or $steps.<id>.…", expr=expr))
    for key in path:
        try:
            node = node[int(key)] if isinstance(node, list) else node[key]
        except (KeyError, IndexError, ValueError, TypeError):
            raise UnresolvedExpression(_("{expr}: '{key}' not found", expr=expr, key=key)) from None
    return node
