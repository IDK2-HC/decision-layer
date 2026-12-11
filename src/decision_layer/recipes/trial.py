"""Verify first-save evidence from an existing draft trial Run."""

from ..core.ids import method_ref
from ..core.models import Recipe, Run, StepRecord
from ..i18n import _
from ..runs.check_evidence import run_response
from ..runs.inventory_gate import INVENTORY_VALIDATOR
from ..service import ScopeIn
from .authoring import RecipeEditError
from .compiler import plan_fingerprint
from .drift import digest


def _scope_identity(scope: ScopeIn) -> str | None:
    dates = scope.confirmed_dates()
    if dates is None:
        return None
    return digest({
        "date_range": dates,
        "time_dimension": scope.time_dimension,
        "inputs": scope.inputs,
        "filters": sorted(digest(item.model_dump(mode="json")) for item in scope.filters),
    })


def _step_passed(record: StepRecord) -> bool:
    if record.result.status != "success":
        return False
    if record.skill is None:
        return not record.result.warnings
    # Skill completion records a standard limitation as prose even after success.
    # The recorded queries and validation distinguish actual failures and warnings.
    return (record.skill.status == "completed" and bool(record.skill.queries)
            and all(query.status == "success" for query in record.skill.queries))


def _trial_snapshot(run: Run) -> Recipe | None:
    snapshot = run.recipe_snapshot
    if (not run.preview or not run.draft_trial or run.origin != "mcp" or run.plan.recipe
            or snapshot is None or snapshot.status != "draft" or not snapshot.compiled_plan):
        return None
    return snapshot


def _recorded_fingerprint(run: Run, snapshot: Recipe) -> str | None:
    plan = snapshot.compiled_plan
    if run.space != snapshot.space or not plan or plan.fingerprint != plan_fingerprint(snapshot, plan):
        return None
    return plan.fingerprint


def _recorded_scope_identity(run: Run) -> str | None:
    try:
        return _scope_identity(ScopeIn.model_validate(run.plan.scope))
    except ValueError:
        return None


def _execution_passed(run: Run, snapshot: Recipe) -> bool:
    if (run.status != "completed" or run.running or run.error or run.active_skill_step
            or run.awaiting_wiring or run.needs_input or run.pending_execution):
        return False
    expected = [(step.id, method_ref(step.method, step.method_version)) for step in snapshot.steps]
    recorded = [(record.step.id, record.method) for record in run.steps]
    validator_count = sum(ref.name != INVENTORY_VALIDATOR for ref in snapshot.validators)
    return (recorded == expected and all(_step_passed(record) for record in run.steps)
            and len(run.validation) == validator_count and not run_response(run).unverified_or_missing)


def trial_passed(run: Run) -> bool:
    """Check whether the recorded draft and its execution can support a first save."""
    snapshot = _trial_snapshot(run)
    return (snapshot is not None
            and _recorded_fingerprint(run, snapshot) is not None
            and _recorded_scope_identity(run) is not None
            and _execution_passed(run, snapshot))


def require_trial(recipe: Recipe, run: Run, scope: ScopeIn) -> None:
    if (snapshot := _trial_snapshot(run)) is None:
        raise RecipeEditError(_("Run an unsaved draft trial before attaching trial evidence."), field="trial")
    fingerprint = _recorded_fingerprint(run, snapshot)
    if (fingerprint is None or snapshot.space != recipe.space or not recipe.compiled_plan
            or fingerprint != recipe.compiled_plan.fingerprint):
        raise RecipeEditError(_("The draft or its Method or Cube definitions changed. Run the trial again."), field="trial")
    tested_scope = _recorded_scope_identity(run)
    if tested_scope is None or _scope_identity(scope) != tested_scope:
        raise RecipeEditError(_("Use the confirmed scope from get_run. If the dates, filters or inputs changed, run the trial again."), field="trial")
    if not _execution_passed(run, snapshot):
        raise RecipeEditError(_("The trial needs every step and required check to pass. Inspect the Run and try again."), field="trial")
