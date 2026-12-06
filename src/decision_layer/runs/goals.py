"""Check result contracts, not the truth of caller-written sentences."""

from ..core.ids import method_ref
from ..core.models import GoalOutcome, Run, RunConclusion, StepRecord, ValidationResult
from ..i18n import _
from ..methods import InvalidBinding
from .inventory_gate import InventoryCheck, inventory_check, inventory_decisions


def validate_outcomes(run: Run, conclusion: RunConclusion | None) -> None:
    outcomes = conclusion.goal_outcomes if conclusion else []
    trial_ids = {trial['id'] for trial in run.experimental_results if trial.get('result', {}).get('status') == 'success'}
    if conclusion and any(set(finding.trial_ids) - trial_ids for finding in conclusion.findings):
        raise InvalidBinding(_("Conclusion evidence must reference a collected successful trial."))
    by_id = {outcome.goal_id: outcome for outcome in outcomes}
    if len(by_id) != len(outcomes) or set(by_id) != {goal.id for goal in run.goals}:
        raise InvalidBinding(_("Record one outcome for every analysis goal."))
    check = inventory_check(run.recipe_snapshot)
    decisions = inventory_decisions(run) if check else {}
    for goal in run.goals:
        outcome = by_id[goal.id]
        if any(index < 0 or index >= len(run.steps) for index in outcome.step_indices):
            raise InvalidBinding(_("Goal evidence must reference recorded step indices."))
        records = [run.steps[index] for index in outcome.step_indices]
        if check:
            _validate_inventory_goal(run, check, outcome, records, decisions.get(goal.id))
        if outcome.status == "provisional":
            trials = [trial for trial in run.experimental_results if trial['id'] in outcome.trial_ids and trial.get('result', {}).get('status') == 'success']
            if not outcome.trial_ids or len(trials) != len(set(outcome.trial_ids)):
                raise InvalidBinding(_("Experimental answers require recorded trial evidence."))
            refs = {ref for trial in trials for ref in trial['result'].get('provenance',{}).get('semantic_refs',[])}
            provided = {cap for trial in trials for cap in trial['result'].get('provides',[])}
            if not set(goal.semantic_refs) <= refs or not set(goal.required_capabilities) <= provided:
                raise InvalidBinding(_("The trial does not cover the goal's recorded inputs and capabilities."))
            if not outcome.reason.strip():
                raise InvalidBinding(_("State that the experimental Method is not yet approved."))
            continue
        if outcome.status == "supported":
            successful = [record.result for record in records if record.result.status == "success" and record.result.primary is not None]
            matching = [result for result in successful
                        if set(goal.semantic_refs) <= set(result.provenance.semantic_refs)]
            provided = set().union(*(set(result.provides) for result in matching))
            refs = set().union(*(set(result.provenance.semantic_refs) for result in matching))
            if not matching or not set(goal.required_capabilities) <= provided or not set(goal.semantic_refs) <= refs:
                raise InvalidBinding(_("The recorded results do not support this goal's required contract."), goal_id=goal.id)
        elif not outcome.reason.strip():
            raise InvalidBinding(_("Unresolved goals need a reason."), goal_id=goal.id)


def _validate_inventory_goal(
    run: Run,
    check: InventoryCheck,
    outcome: GoalOutcome,
    records: list[StepRecord],
    decision: ValidationResult | None,
) -> None:
    goal_id = outcome.goal_id
    checked_goal = goal_id in check.targets
    if checked_goal:
        disposition = decision.details.get("disposition") if decision else "blocked"
        if disposition and outcome.status != disposition:
            raise InvalidBinding(
                _(
                    "The recorded inventory check requires this outcome to stay {status}.",
                    status=disposition,
                ),
                goal_id=goal_id,
                expected_status=disposition,
                check_code=decision.code
                if decision
                else "INVENTORY_COVERAGE_NOT_CHECKED",
            )
        if outcome.status in ("supported", "provisional") and (
            not decision or decision.status != "pass"
        ):
            raise InvalidBinding(
                _(
                    "This goal requires a successful inventory check for its recorded scope."
                ),
                goal_id=goal_id,
                check_code="INVENTORY_COVERAGE_NOT_CHECKED",
            )
    if outcome.status == "provisional":
        raise InvalidBinding(
            _("This goal requires governed execution evidence for its recorded scope."),
            goal_id=goal_id,
        )
    if any(goal_id not in record.step.goal_ids for record in records):
        raise InvalidBinding(
            _("Use only steps recorded for this goal as supporting evidence."),
            goal_id=goal_id,
        )
    if not checked_goal or outcome.status != "supported":
        return

    invocation = run.recipe_invocation
    aliases = invocation.step_id_map if invocation else {}
    required = {}
    after_check = False
    for step in run.recipe_snapshot.steps:
        if after_check and goal_id in step.goal_ids:
            required[aliases.get(step.id, step.id)] = method_ref(
                step.method, step.method_version
            )
        if step.id == check.step_id:
            after_check = True
    if not required:
        return
    producer_id = aliases.get(check.step_id, check.step_id)
    after_check = False
    completed = {}
    for index, record in enumerate(run.steps):
        if after_check and (
            record.step.id in required
            and record.method == required[record.step.id]
            and record.result.status == "success"
            and goal_id in record.step.goal_ids
            and not record.step.exploration
            and record.invocation_id == (invocation.id if invocation else None)
        ):
            completed[record.step.id] = index
        if record.step.id == producer_id:
            after_check = True
    if completed.keys() != required.keys() or not (
        set(completed.values()) & set(outcome.step_indices)
    ):
        raise InvalidBinding(
            _(
                "Complete and cite the verified steps after the inventory check for this goal."
            ),
            goal_id=goal_id,
            check_code="INVENTORY_FOLLOWUP_NOT_VERIFIED",
        )
