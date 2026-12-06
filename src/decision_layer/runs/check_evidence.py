"""Project performed checks and missing evidence from a Run without modifying it."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from ..core.models import Run, ValidationResult
from ..i18n import _
from .inventory_gate import (
    INVENTORY_VALIDATOR,
    InventoryCheck,
    inventory_check,
    inventory_decisions,
)


class CheckEvidence(BaseModel):
    id: str
    source: Literal["recipe", "step", "query"]
    status: Literal["pass", "warning", "fail", "not_run"]
    code: str
    reason: str
    scope: dict[str, Any]
    validator: str | None = None
    step_id: str | None = None
    goal_id: str | None = None
    disposition: Literal["blocked", "inconclusive"] | None = None
    observed_count: int | None = None


class RunResponse(Run):
    verified_checks: list[CheckEvidence]
    unverified_or_missing: list[CheckEvidence]


def run_response(run: Run) -> RunResponse:
    checks: list[CheckEvidence] = []
    scope = {
        name: run.plan.scope[name]
        for name in ("date_range", "time_dimension", "filters")
        if name in run.plan.scope
    }
    for index, validation in enumerate(run.validation):
        if validation.validator != INVENTORY_VALIDATOR:
            checks.append(
                _validation_evidence(f"recipe:{index}", "recipe", validation, scope)
            )

    for index, record in enumerate(run.steps):
        step_id = record.step.id or f"step_{index + 1}"
        attempt_indices = [
            i
            for i, attempt in enumerate(run.query_attempts)
            if attempt.step_id == step_id
        ]
        step_scope = {"run": scope, "query_attempt_indices": attempt_indices}
        for ordinal, validation in enumerate(record.result.validation):
            if validation.validator != INVENTORY_VALIDATOR:
                checks.append(
                    _validation_evidence(
                        f"step:{index}:{ordinal}",
                        "step",
                        validation,
                        step_scope,
                        step_id,
                    )
                )

    for index, attempt in enumerate(run.query_attempts):
        time = attempt.spec.time
        query_scope = {
            "date_range": time.date_range if time else None,
            "time_dimension": time.dimension if time else None,
            "filters": [item.model_dump(mode="json") for item in attempt.spec.filters],
            "measures": attempt.spec.measures,
            "dimensions": attempt.spec.dimensions,
        }
        success = attempt.status == "success"
        checks.append(
            CheckEvidence(
                id=f"query:{index}",
                source="query",
                status="pass"
                if success
                else ("not_run" if attempt.status == "running" else "fail"),
                code="QUERY_EXECUTED"
                if success
                else (attempt.error_code or "QUERY_NOT_COMPLETED"),
                reason=_("The query executed for the recorded scope.")
                if success
                else _("The query did not complete."),
                scope=query_scope,
                step_id=attempt.step_id,
            )
        )

    if check := inventory_check(run.recipe_snapshot):
        checks.extend(_inventory_evidence(run, check, scope))

    return RunResponse(
        **dict(run),
        verified_checks=[check for check in checks if check.status == "pass"],
        unverified_or_missing=[check for check in checks if check.status != "pass"],
    )


def _validation_evidence(
    identifier: str,
    source: Literal["recipe", "step"],
    validation: ValidationResult,
    scope: dict[str, Any],
    step_id: str | None = None,
) -> CheckEvidence:
    return CheckEvidence(
        id=identifier,
        source=source,
        status="not_run" if validation.code == "SKIPPED" else validation.status,
        validator=validation.validator,
        code=validation.code,
        reason=validation.message,
        scope=scope,
        step_id=step_id,
    )


def _inventory_evidence(
    run: Run, check: InventoryCheck, scope: dict[str, Any]
) -> list[CheckEvidence]:
    evidence = []
    decisions = inventory_decisions(run)
    aliases = run.recipe_invocation.step_id_map if run.recipe_invocation else {}
    producer_id = aliases.get(check.step_id, check.step_id)
    pending = (
        run.running or run.active_skill_step or run.awaiting_wiring or run.needs_input
    )
    settled = run.status != "open" or (not pending and bool(run.steps or run.error))
    target_scopes = {
        goal: dict(zip(check.key_columns, values, strict=True))
        for goal, values in check.targets.items()
    }
    for goal_id, target_scope in target_scopes.items():
        decision = decisions.get(goal_id)
        evidence.append(
            CheckEvidence(
                id=f"inventory:{goal_id}",
                source="step",
                status=decision.status if decision else "not_run",
                code=decision.code if decision else "INVENTORY_COVERAGE_NOT_CHECKED",
                reason=decision.message
                if decision
                else _("Inventory coverage was not checked for this scope."),
                scope=target_scope,
                validator=INVENTORY_VALIDATOR,
                step_id=producer_id,
                goal_id=goal_id,
                disposition=decision.details.get("disposition")
                if decision
                else ("blocked" if settled else None),
                observed_count=decision.details.get("observed_count")
                if decision
                else None,
            )
        )

    recorded = {record.step.id for record in run.steps}
    passed_producer = False
    for index, step in enumerate(run.recipe_snapshot.steps):
        name = step.id or f"step_{index + 1}"
        current_id = aliases.get(name, name)
        if current_id == producer_id:
            passed_producer = True
        elif current_id not in recorded:
            if passed_producer:
                for goal_id in step.goal_ids:
                    decision = decisions.get(goal_id)
                    evidence.append(
                        CheckEvidence(
                            id=f"unexecuted:{index}:{goal_id}",
                            source="step",
                            status="not_run",
                            code="STEP_NOT_EXECUTED",
                            reason=_("The planned step did not run."),
                            scope=target_scopes[goal_id],
                            step_id=current_id,
                            goal_id=goal_id,
                            disposition=decision.details.get("disposition")
                            if decision
                            else ("blocked" if settled else None),
                        )
                    )
            else:
                evidence.append(
                    CheckEvidence(
                        id=f"unexecuted:{index}",
                        source="step",
                        status="not_run",
                        code="STEP_NOT_EXECUTED",
                        reason=_("The planned step did not run."),
                        scope=scope,
                        step_id=current_id,
                    )
                )
    return evidence
