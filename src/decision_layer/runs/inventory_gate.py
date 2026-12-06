"""Evaluate the pinned inventory coverage check for each configured analysis goal."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ..core.errors import DecisionLayerError
from ..core.ids import method_ref
from ..core.models import Recipe, Result, Run, ValidationResult
from ..i18n import _


INVENTORY_VALIDATOR = "inventory.coverage.v1"

InventoryIdentifier = Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")]
GoalIdentifier = Annotated[str, StringConstraints(strict=True, pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")]
InventoryLabel = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=128, pattern=r"\S")]


class InventoryGateError(DecisionLayerError):
    code = "RECIPE_VALIDATION_BLOCKED"
    http_status = 409


class InventoryCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: InventoryIdentifier
    key_columns: tuple[InventoryLabel, InventoryLabel]
    unknown_count_column: InventoryLabel
    targets: dict[GoalIdentifier, tuple[InventoryLabel, InventoryLabel]] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def unique_columns_and_scopes(self):
        if len({*self.key_columns, self.unknown_count_column}) != 3:
            raise ValueError(_("The inventory check needs two distinct key columns and a third count column."))
        if len(set(self.targets.values())) != len(self.targets):
            raise ValueError(_("Each inventory check goal needs a distinct product and warehouse pair."))
        return self


def inventory_check(recipe: Recipe | None) -> InventoryCheck | None:
    matches = [ref for ref in recipe.validators if ref.name == INVENTORY_VALIDATOR] if recipe else []
    if len(matches) > 1:
        raise ValueError(_("A Recipe can declare only one inventory coverage check."))
    return InventoryCheck.model_validate(matches[0].params) if matches else None


def validate_inventory_recipe(recipe: Recipe) -> None:
    check = inventory_check(recipe)
    if check is None:
        return
    steps = recipe.steps
    ids = [step.id for step in steps]
    if recipe.mode != "pipeline" or check.step_id not in ids:
        raise ValueError(_("The inventory coverage Method must identify a step in a pipeline Recipe."))
    if len(set(ids)) != len(ids) or any(not step.id or not step.method_version or step.exploration for step in steps):
        raise ValueError(_("Inventory coverage Recipes need unique step IDs and pinned Method versions."))
    index = ids.index(check.step_id)
    producer = steps[index]
    goals = set(check.targets)
    if producer.goal_ids and (set(producer.goal_ids) != goals or len(producer.goal_ids) != len(goals)):
        raise ValueError(_("The inventory coverage step must cover every configured inventory goal."))
    if any(not step.goal_ids or set(step.goal_ids) - goals or len(set(step.goal_ids)) != len(step.goal_ids)
           for step in steps[index + 1:]):
        raise ValueError(_("Every step after inventory coverage must name its configured inventory goals."))


def _decision(
    goal_id: str,
    scope: dict[str, str],
    code: str,
    message: str,
    disposition: Literal["blocked", "inconclusive"] | None = None,
    observed_count: int | None = None,
) -> ValidationResult:
    details = {"goal_id": goal_id, "scope": scope}
    if disposition is not None:
        details["disposition"] = disposition
    if observed_count is not None:
        details["observed_count"] = observed_count
    return ValidationResult(validator=INVENTORY_VALIDATOR, status="fail" if disposition else "pass",
                            code=code, message=message, details=details)


def inventory_results(check: InventoryCheck, result: Result | None) -> list[ValidationResult]:
    table = result.primary if result is not None and result.status == "success" else None
    rows = table.data if table is not None and table.type == "table" and isinstance(table.data, list) else None
    decisions = []
    for goal_id, target in check.targets.items():
        scope = dict(zip(check.key_columns, target, strict=True))
        if rows is None:
            decisions.append(_decision(goal_id, scope, "INVENTORY_COVERAGE_NOT_COMPUTED",
                                       _("The Method did not produce inventory coverage evidence."), "blocked"))
            continue
        matches = [row for row in rows if isinstance(row, dict)
                   and all(type(row.get(key)) is str and row[key] == value for key, value in scope.items())]
        if not matches:
            decisions.append(_decision(goal_id, scope, "INVENTORY_SCOPE_MISSING",
                                       _("There is no inventory coverage row for this product and warehouse."), "inconclusive"))
        elif len(matches) > 1:
            decisions.append(_decision(goal_id, scope, "INVENTORY_SCOPE_DUPLICATE",
                                       _("Multiple inventory coverage rows match this product and warehouse."), "inconclusive"))
        else:
            count = matches[0].get(check.unknown_count_column)
            if type(count) is not int or count < 0:
                decisions.append(_decision(goal_id, scope, "INVENTORY_COUNT_UNKNOWN",
                                           _("The count of unverified inventory locations is unknown."), "inconclusive"))
            elif count > 0:
                decisions.append(_decision(goal_id, scope, "INVENTORY_LOCATIONS_UNVERIFIED",
                                           _("Some inventory locations for this product and warehouse are unverified."),
                                           "blocked", count))
            else:
                decisions.append(_decision(goal_id, scope, "INVENTORY_COVERAGE_VERIFIED",
                                           _("The inventory coverage row reports zero unverified locations."), observed_count=count))
    return decisions


def inventory_decisions(run: Run) -> dict[str, ValidationResult]:
    recipe = run.recipe_snapshot
    check = inventory_check(recipe)
    if check is None:
        return {}
    producer = next((step for step in recipe.steps if step.id == check.step_id), None)
    if producer is None or not producer.method_version:
        return {}
    pinned_method = method_ref(producer.method, producer.method_version)
    invocation = run.recipe_invocation
    producer_id = invocation.step_id_map.get(check.step_id, check.step_id) if invocation else check.step_id
    record = next((record for record in run.steps
                   if record.step.id == producer_id and record.method == pinned_method
                   and not record.step.exploration and (invocation is None or record.invocation_id == invocation.id)), None)
    if record is None:
        return {}
    decisions = {}
    for result in record.result.validation:
        goal_id = result.details.get("goal_id")
        if result.validator != INVENTORY_VALIDATOR or not isinstance(goal_id, str) or goal_id not in check.targets:
            continue
        scope = dict(zip(check.key_columns, check.targets[goal_id], strict=True))
        if result.details.get("scope") == scope:
            decisions[goal_id] = result
    return decisions
