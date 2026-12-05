"""Describe and bind result inputs that Methods leave to earlier steps."""

from ..core.ids import is_semantic_ref
from ..i18n import _
from ..methods import InvalidBinding
from .wiring import _bound_group_members, fixed_parameters, instruction_sources, mentions, missing_required_filters, short


def planned_handoffs(recipe, target, kind):
    plan = recipe.compiled_plan
    if not plan or plan.handoffs is None:
        return None
    return {item.target_input: item.from_step_id for item in plan.handoffs
            if item.to_step_id == target and item.kind == kind}


def filter_members(step, manifest, name):
    """Fields a filter can use on every receiving table or a declared Skill role."""
    spec = manifest.parameters[name]
    if spec.semantic_role:
        return _bound_group_members(step, manifest, [spec.semantic_role])
    tables = [
        _bound_group_members(step, manifest, [*table.dimensions, *table.columns, table.entity])
        for table in manifest.data_inputs.values() if table.filters_parameter == name
    ]
    return set.intersection(*tables) if tables else set()


def ranked_inputs(recipe, step, manifest):
    fixed = fixed_parameters(recipe, step)
    return {
        name: filter_members(step, manifest, name)
        for name, spec in manifest.parameters.items()
        if spec.type == "filters" and not spec.result_port
        and name not in step.params and name not in fixed
        and (not spec.source_policy or "step" in spec.source_policy.allowed)
    }


def earlier_steps(recipe, step_index, uses=()):
    return [
        (step.id or f"step_{index + 1}", step)
        for index, step in enumerate(recipe.steps[:step_index])
        if not uses or (step.id or f"step_{index + 1}") in uses
    ]


def _method(registry, step):
    try:
        return registry.get(step.method, step.method_version).manifest
    except InvalidBinding:
        return None


def _port_inputs(recipe, step, manifest):
    fixed = fixed_parameters(recipe, step)
    return {
        name: spec for name, spec in manifest.parameters.items()
        if spec.result_port and name not in step.params and name not in fixed
        and (not spec.source_policy or "step" in spec.source_policy.allowed)
    }


def _port_sources(priors, step, spec, registry):
    for step_id, prior in priors:
        method = _method(registry, prior)
        port = method.result_ports.get(spec.result_port) if method else None
        if not port:
            continue
        if spec.type == port.type == "table":
            yield step_id, port, None, None
        if spec.type == "filters" and port.type == "table" and port.path == "primary.data":
            member = step.bindings.get(spec.semantic_role)
            output = method.result_outputs.get(spec.result_port)
            columns = [label for role, label in (output.keys if output else {}).items()
                       if is_semantic_ref(member) and prior.bindings.get(role) == member]
            if len(columns) == 1:
                yield step_id, port, member, columns[0]


def result_handoffs(recipe, registry):
    """Display compatible links before execution. No values are implied or saved."""
    if recipe.mode != "pipeline":
        return []
    links = []
    for i, step in enumerate(recipe.steps):
        method = _method(registry, step)
        authored = instruction_sources(step.purpose)
        if not method or (step.uses and authored is None) or not step.purpose:
            continue
        priors = earlier_steps(recipe, i)
        if authored is not None:
            priors = [(source, prior) for source, prior in priors if source in authored]
        target = step.id or f"step_{i + 1}"
        for name, spec in _port_inputs(recipe, step, method).items():
            sources = list(_port_sources(priors, step, spec, registry))
            if len(sources) == 1:
                source, port, member, _column = sources[0]
                links.append(_hint(source, target, port.label, name, member, "port"))
        if recipe.selections:
            continue
        required = missing_required_filters(step, method, fixed_parameters(recipe, step))
        for name, members in ranked_inputs(recipe, step, method).items():
            matches = []
            for source, prior in priors:
                producer = _method(registry, prior)
                if not producer or producer.implementation == "skill" or len(producer.selection_outputs) != 1:
                    continue
                intersection = members & _bound_group_members(prior, producer, producer.roles)
                if len(intersection) != 1:
                    continue
                member = next(iter(intersection))
                reuses_choice = any(link["from_step_id"] == source and link["member"] == member for link in links)
                if name in required or (reuses_choice and short(member) in mentions(step.purpose)):
                    matches.append(_hint(source, target, method.parameters[name].label, name, member, "ranked"))
            if len(matches) == 1:
                links.append(matches[0])
    return links


def _hint(source, target, label, name, member, kind):
    return {"from_step_id": source, "to_step_id": target, "output": label or name,
            "target_input": name, "member": member, "kind": kind}


def infer_port_handoffs(run, step, step_index, registry):
    """Use a producer's declared output and verify its successful record in this invocation."""
    recipe, invocation = run.recipe_snapshot, run.recipe_invocation
    if not recipe or not invocation or not step.purpose:
        return step
    method = registry.get(step.method, step.method_version).manifest
    if not _port_inputs(recipe, step, method):
        return step
    aliases = invocation.step_id_map
    target = recipe.steps[step_index].id or f"step_{step_index + 1}"
    planned = planned_handoffs(recipe, target, "port")
    priors = [(aliases.get(sid, sid), prior) for sid, prior in earlier_steps(recipe, step_index)
              if not step.uses or aliases.get(sid, sid) in step.uses]
    values = {}
    for name, spec in _port_inputs(recipe, step, method).items():
        if planned is not None and name not in planned:
            continue
        possible = priors if planned is None else [
            (source, prior) for source, prior in priors
            if source == aliases.get(planned[name], planned[name])
        ]
        sources = list(_port_sources(possible, step, spec, registry))
        if len(sources) != 1:
            raise InvalidBinding(_("Choose one compatible earlier output for {input}.", input=spec.label or name),
                                 field=f"params.{name}")
        source, port, member, column = sources[0]
        record = next((item for item in run.steps
                       if item.step.id == source and item.invocation_id == invocation.id), None)
        if not record or record.result.status != "success":
            raise InvalidBinding(_("The earlier output for {input} did not succeed.", input=spec.label or name),
                                 field=f"params.{name}")
        if column:
            table = record.result.primary
            if not table or not isinstance(table.data, list) or not 1 <= len(table.data) <= 100 or not any(
                    item.name == column and item.ref == member for item in table.columns):
                raise InvalidBinding(_("The earlier table does not identify the required Cube field."),
                                     field=f"params.{name}")
            values[name] = {"source": "rows", "step_id": source, "column": column,
                            "top": len(table.data), "label": port.label}
        else:
            values[name] = f"$steps.{source}.{port.path}"
    return step.model_copy(update={"params": {**step.params, **values}}) if values else step


def add_handoff_evidence(run, resolutions):
    """Carry the selection reason and source label through successive verified results."""
    for item in resolutions:
        step_id = item["source"].get("step_id")
        if not step_id or item.get("selection"):
            continue
        source = next((step for step in reversed(run.steps) if step.step.id == step_id), None)
        if not source:
            continue
        choice = next((value["selection"] for value in source.input_resolutions
                       if value.get("selection", {}).get("reason")), {})
        reason = choice.get("reason") or (source.skill.completion_reason if source.skill else None)
        if reason:
            table = source.result.primary
            item["selection"] = {"step_id": step_id, "reason": reason,
                                 "output": item["source"].get("label") or (table.title if table else None)}
            if choice.get("ranks"):
                item["selection"]["ranks"] = choice["ranks"]
                item["selection"]["chosen_from_step_id"] = choice.get("chosen_from_step_id") or choice.get("step_id")
        if source.skill and source.skill.completion_reason:
            item["source_note"] = source.skill.completion_reason
