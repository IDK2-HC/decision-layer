"""Check result contracts, not the truth of caller-written sentences."""
from ..i18n import _
from ..methods import InvalidBinding


def validate_outcomes(run, conclusion):
    outcomes = conclusion.goal_outcomes if conclusion else []
    trial_ids = {trial['id'] for trial in run.experimental_results if trial.get('result', {}).get('status') == 'success'}
    if conclusion and any(set(finding.trial_ids) - trial_ids for finding in conclusion.findings):
        raise InvalidBinding(_("Conclusion evidence must reference a collected successful trial."))
    by_id = {outcome.goal_id: outcome for outcome in outcomes}
    if len(by_id) != len(outcomes) or set(by_id) != {goal.id for goal in run.goals}:
        raise InvalidBinding(_("Record one outcome for every analysis goal."))
    for goal in run.goals:
        outcome = by_id[goal.id]
        if any(index < 0 or index >= len(run.steps) for index in outcome.step_indices):
            raise InvalidBinding(_("Goal evidence must reference recorded step indices."))
        records = [run.steps[index] for index in outcome.step_indices]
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
