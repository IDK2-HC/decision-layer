"""Recipe steps the AI connects when the Run reaches them (ADR-154).

A Recipe step keeps whatever its author fixed. When a required input of its Method is still
empty, the step is *open*: the pipeline pauses there and the agent fills the gaps with
run_step. It reads the step's instruction (`purpose`, where `@cube.member` names a field it must
use), the results of the steps the step `uses`, and the Method's contract.

The server keeps the fixed parts, accepts an earlier result only as a reference (never copied
values), requires every step in `uses` and every mentioned field, maps dates onto the Recipe's
named periods, and records what the agent chose so it can be pinned into the Recipe later.
A step whose required inputs are all fixed runs as written, so a fully fixed Recipe is
deterministic and an open one stays inspectable.
"""

from __future__ import annotations

import re
from typing import Any

from ..core.ids import is_semantic_ref
from ..core.models import AgentSelectionChoice, PlanStep, RecordedAgentSelection, StepSelectionSource
from ..i18n import _
from ..methods import InvalidBinding

MENTION = re.compile(r"@([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)(?![A-Za-z0-9_]|\.[A-Za-z0-9_])")
STEP_INSTRUCTION_LIMIT = 3_000


def instruction_length(text: str, resolved=None) -> int:
    """Count prose, consulting the caller's catalog when it is available."""
    def count_or_skip(match):
        return "" if resolved is None or resolved(f"{match[1]}.{match[2]}") else match[0]

    return len(MENTION.sub(count_or_skip, text).strip())


def has_unresolved_mentions(text: str) -> bool:
    return "@" in MENTION.sub("", text)


_STEP_RESULT = re.compile(r"\[\[step:([A-Za-z_][A-Za-z0-9_-]*)\]\]")
_NO_STEP_RESULT = "[[no-step-result]]"


def instruction_sources(purpose):
    """Earlier step IDs addressed in one receiving instruction, or None for legacy inference."""
    purpose = purpose or ""
    sources = list(dict.fromkeys(_STEP_RESULT.findall(purpose)))
    return sources if sources else [] if _NO_STEP_RESULT in purpose else None


def authored_instruction(purpose):
    return _STEP_RESULT.sub("", (purpose or "").replace(_NO_STEP_RESULT, "")).strip()

def mentions(text: str | None) -> list[str]:
    """`cube.member` names written as `@cube.member` in an instruction, in order."""
    return list(dict.fromkeys(f"{cube}.{member}" for cube, member in MENTION.findall(text or "")))


def short(ref: Any) -> str | None:
    """`cube://instance/cube/member` → `cube.member`."""
    if not isinstance(ref, str) or "://" not in ref:
        return None
    parts = ref.split("://", 1)[1].split("/")
    return ".".join(parts[-2:]) if len(parts) >= 3 else None


def step_mentions(step: PlanStep) -> list[str]:
    return list(dict.fromkeys([*mentions(step.purpose), *(short(ref) for ref in step.field_refs or [])]))


def recipe_mentions(recipe) -> set[str]:
    return {key for step in recipe.steps for key in step_mentions(step)} if recipe else set()


def references(value: Any, found: set[str], selections: dict[str, StepSelectionSource] | None = None,
               aliases: dict[str, str] | None = None) -> None:
    """Earlier step ids a value reads (`$steps.<id>…` or `{source: step, step_id}`)."""
    if isinstance(value, str) and value.startswith("$steps."):
        found.add(value.split(".")[1])
    elif isinstance(value, dict):
        if value.get("source") in ("step", "rows") and isinstance(value.get("step_id"), str):
            found.add(value["step_id"])
        if value.get("source") == "selection" and isinstance(value.get("name"), str):
            ref = (selections or {}).get(value["name"])
            if ref is not None:
                found.add((aliases or {}).get(ref.step_id, ref.step_id))
        for item in value.values():
            references(item, found, selections, aliases)
    elif isinstance(value, list):
        for item in value:
            references(item, found, selections, aliases)


def selection_names(value: Any) -> set[str]:
    if isinstance(value, dict):
        if value.get("source") == "selection" and isinstance(value.get("name"), str):
            return {value["name"]}
        return set().union(*(selection_names(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(selection_names(item) for item in value))
    return set()


def scope_fields(steps: list[PlanStep]) -> set[str]:
    def visit(value: Any):
        if isinstance(value, str) and value.startswith("$scope."):
            yield value.split(".")[1]
        elif isinstance(value, (dict, list)):
            for item in value.values() if isinstance(value, dict) else value:
                yield from visit(item)

    return {name for step in steps for name in visit([step.bindings, step.params])}


def step_uses(step: PlanStep, selections: dict[str, StepSelectionSource] | None = None,
              aliases: dict[str, str] | None = None) -> list[str]:
    """The lines into a step: what it declares in `uses` and what its fixed inputs read."""
    found: set[str] = set()
    references(step.bindings, found, selections, aliases)
    references(step.params, found, selections, aliases)
    authored = instruction_sources(step.purpose)
    declared = step.uses if authored is None else [(aliases or {}).get(sid, sid) for sid in authored]
    return list(dict.fromkeys([*declared, *sorted(found)]))


def connect_uses(recipe):
    """Write every read into `uses`, in run order, so the YAML lists each step's incoming lines."""
    if recipe.mode != "pipeline":
        return recipe
    order = [step.id for step in recipe.steps if step.id]
    steps, changed = [], False
    for step in recipe.steps:
        found = set(step_uses(step, recipe.selections))
        uses = [sid for sid in order if sid in found] + [sid for sid in step.uses if sid not in order]
        changed |= uses != step.uses
        steps.append(step if uses == step.uses else step.model_copy(update={"uses": uses}))
    return recipe.model_copy(update={"steps": steps}) if changed else recipe


def fixed_parameters(recipe, step: PlanStep) -> dict[str, Any]:
    policy = recipe.method_parameters.get(step.method) if recipe else None
    return dict(policy.fixed) if policy else {}


def open_inputs(step: PlanStep, manifest, fixed: dict[str, Any] | None = None) -> list[str]:
    """Required inputs this step leaves to the agent. Empty means the step runs as written."""
    missing: list[str] = []
    groups: dict[str, list[str]] = {}
    for name, role in manifest.roles.items():
        if role.exclusive_group:
            groups.setdefault(role.exclusive_group, []).append(name)
        elif role.required and not step.bindings.get(name):
            missing.append(name)
    for names in groups.values():
        if not any(step.bindings.get(name) for name in names):
            missing.append(names[0])
    params = {**step.params, **(fixed or {})}
    for name, spec in manifest.parameters.items():
        if spec.required and params.get(name, spec.default) is None:
            missing.append(name)
    return missing


def _input_spec(name: str, manifest) -> dict[str, Any]:
    if name in manifest.roles:
        role = manifest.roles[name]
        group = [key for key, other in manifest.roles.items() if role.exclusive_group and other.exclusive_group == role.exclusive_group]
        return {"input": "binding", "semantic_kind": role.kind, "label": role.label or name, "description": role.description,
                "multiple": role.multiple, **({"one_of": group} if len(group) > 1 else {})}
    spec = manifest.parameters[name]
    return {"input": "param", "type": spec.type, "label": spec.label or name, "description": spec.description,
            **({"enum": spec.enum} if spec.enum else {})}


def accepts(manifest) -> list[dict[str, Any]]:
    """A Method's condition lists and the fields each can narrow by, as people read them (ADR-168).
    `fields` is None when the list takes any field (a query Skill)."""
    found = []
    for name, spec in manifest.parameters.items():
        if spec.type != "filters":
            continue
        tables = [table for table in manifest.data_inputs.values() if table.filters_parameter == name]
        if manifest.implementation == "skill":
            fields = None
        else:
            fields = sorted({manifest.roles[column].label or column for table in tables for column in table.columns
                             if column in manifest.roles and manifest.roles[column].kind != "measure"})
            if not fields:
                continue
        found.append({"parameter": name, "label": spec.label or name, "fields": fields})
    return found


def missing_required_filters(step: PlanStep, manifest, fixed: dict[str, Any]) -> set[str]:
    return {name for name, spec in manifest.parameters.items()
            if spec.type == "filters" and spec.required and spec.default is None
            and name not in step.params and name not in fixed}


def _bound_group_members(step, manifest, roles) -> set[str]:
    members = set()
    for name in roles:
        role = manifest.roles.get(name)
        if not role or role.kind not in ("dimension", "entity", "time_dimension"):
            continue
        value = step.bindings.get(name)
        members.update(ref for ref in (value if isinstance(value, list) else [value]) if is_semantic_ref(ref))
    return members


def infer_ranked_handoff(run, step: PlanStep, step_index: int, registry) -> tuple[PlanStep, dict[str, StepSelectionSource]]:
    """Bind one exact ranked-result handoff in the execution view of a Recipe step."""
    recipe, invocation = run.recipe_snapshot, run.recipe_invocation
    if not recipe or recipe.selections or not invocation or not (step.uses or (step.purpose or "").strip()):
        return step, {}
    manifest = registry.get(step.method, step.method_version).manifest
    fixed = fixed_parameters(recipe, step)
    required = missing_required_filters(step, manifest, fixed)
    if not required and not invocation.selection_choices:
        return step, {}
    from .handoffs import planned_handoffs, ranked_inputs

    destinations = ranked_inputs(recipe, step, manifest)
    if not any(destinations.values()):
        return step, {}

    from ..runs.expressions import complete_selection

    earlier_ids = {prior.id or f"step_{index}" for index, prior in enumerate(recipe.steps[:step_index], start=1)}
    earlier_ids = {invocation.step_id_map.get(sid, sid) for sid in earlier_ids}
    if step.uses:
        earlier_ids.intersection_update(step.uses)
    target = recipe.steps[step_index].id or f"step_{step_index + 1}"
    planned = planned_handoffs(recipe, target, "ranked")
    mentioned = set(mentions(step.purpose))
    routes = []
    for index, record in enumerate(run.steps, start=1):
        if (record.invocation_id != invocation.id or record.step.id not in earlier_ids
                or record.result.status != "success"):
            continue
        producer = registry.get(record.step.method, record.step.method_version).manifest
        for ordinal, output_name in enumerate(producer.selection_outputs, start=1):
            alias = f"ranked_{index}_{ordinal}"
            output = record.result.selections.get(output_name)
            if ((output is not None and output.kind != "ranked_groups")
                    or (producer.implementation == "skill" and output_name == "selected_group")):
                continue
            members = {entry.path[-1].member for entry in output.candidates} if output and output.candidates else _bound_group_members(record.step, producer, producer.roles)
            for parameter, eligible in destinations.items():
                if planned is not None and (
                    parameter not in planned
                    or record.step.id != invocation.step_id_map.get(planned[parameter], planned[parameter])
                ):
                    continue
                matching_members = eligible & members
                if not matching_members:
                    continue
                if parameter not in required and (alias not in invocation.selection_choices
                        or (not step.uses and not any(short(member) in mentioned for member in matching_members))):
                    continue
                field = f"params.{parameter}"
                ref = StepSelectionSource(source="step", step_id=record.step.id, output=output_name,
                                          select="agent", project="filters", label=manifest.parameters[parameter].label[:80] or None)
                _source_result, ranked = complete_selection(ref, record.result, field)
                # Compare the actual filter leaf as well as the descriptive path with the receiving member.
                if len(members) != 1 or any(entry.filters and (
                        entry.filters[-1].member != entry.path[-1].member
                        or entry.filters[-1].operator != "equals"
                        or entry.filters[-1].values != [entry.path[-1].value]
                ) for entry in ranked.candidates):
                    raise InvalidBinding(_("The ranking does not identify one Cube member for the linked filter."), field=field)
                routes.append((parameter, alias, ref))
    if not routes:
        return step, {}
    if len(routes) != 1:
        raise InvalidBinding(_("Multiple ranked results or filter inputs match this step. Keep one compatible connection or set the filter explicitly."))
    parameter, alias, ref = routes[0]
    return step.model_copy(update={"params": {**step.params, parameter: {"source": "selection", "name": alias}}}), {alias: ref}


def pending_agent_selections(run, step: PlanStep, inferred: dict[str, StepSelectionSource] | None = None) -> dict[str, StepSelectionSource]:
    recipe, invocation = run.recipe_snapshot, run.recipe_invocation
    if not recipe or not invocation:
        return {}
    names = selection_names(step.params)
    declarations = {name: ref.model_copy(update={"step_id": invocation.step_id_map.get(ref.step_id, ref.step_id)})
                    for name, ref in recipe.selections.items()}
    return {
        name: ref for name, ref in {**declarations, **(inferred or {})}.items()
        if name in names and ref.select == "agent" and name not in invocation.selection_choices
    }


def _agent_output(run, name: str, ref: StepSelectionSource):
    from ..runs.expressions import UnresolvedExpression, complete_selection

    producer = next((record for record in run.steps
                     if record.step.id == ref.step_id and record.invocation_id == run.recipe_invocation.id), None)
    _result, output = complete_selection(ref, producer.result if producer else None, f"selections.{name}")
    if output.kind != "ranked_groups":
        raise UnresolvedExpression(_("This shared selection requires a complete ranked output."), field=f"selections.{name}")
    return producer, output


def record_agent_selections(run, step: PlanStep, choices: dict[str, AgentSelectionChoice], requested: set[str],
                            inferred: dict[str, StepSelectionSource] | None = None):
    from ..runs.expressions import agent_candidates, selection_filters

    pending = pending_agent_selections(run, step, inferred)
    locked = run.recipe_invocation.selection_choices if run.recipe_invocation else {}
    repeated = set(choices) & requested & set(locked)
    if set(choices) - repeated != set(pending):
        raise InvalidBinding(_("Choose exactly the shared selections requested by this step: {names}.",
                               names=", ".join(pending) or "-"))
    for name in repeated:
        choice, saved = choices[name], locked[name]
        if (choice.ranks, choice.reason) != (saved.ranks, saved.reason):
            raise InvalidBinding(_("A recorded choice cannot be changed in this Recipe Run."))
    recorded = {}
    for name, ref in pending.items():
        choice = choices[name]
        field = f"selections.{name}"
        _producer, output = _agent_output(run, name, ref)
        selected = agent_candidates(output, choice.ranks, field)
        selection_filters(selected, field)
        recorded[name] = RecordedAgentSelection(step_id=ref.step_id, output=ref.output, candidates=selected,
                                               **choice.model_dump())
    return recorded


def wiring_request(run, step: PlanStep, index: int, registry, inferred: dict[str, StepSelectionSource] | None = None) -> dict[str, Any]:
    """What the agent needs to connect one open step."""
    recipe = run.recipe_snapshot
    method = registry.get(step.method, step.method_version)
    manifest = method.manifest
    records = {record.step.id: record for record in run.steps if record.step.id}
    uses = []
    link_kind = "ai" if accepts(manifest) else "context"
    aliases = run.recipe_invocation.step_id_map if run.recipe_invocation else {}
    sources = [ref.step_id for ref in (inferred or {}).values()]
    for used in dict.fromkeys([*step_uses(step, recipe.selections, aliases), *sources]):
        record = records.get(used)
        selections = {name: {"kind": output.kind, "rank_by": output.rank_by, "direction": output.direction,
                             "candidates": len(output.candidates), "complete": output.complete}
                      for name, output in (record.result.selections.items() if record else [])}
        # What the agent may point at: columns linked to fields, and the first rows to choose from.
        table = record.result.primary if record and record.result.status == "success" else None
        rows = table.data if table is not None and isinstance(table.data, list) else []
        linked = {column.name: column.ref for column in (table.columns if table is not None else [])}
        if not linked and rows and isinstance(rows[0], dict):  # Skill query rows are keyed by semantic refs
            from ..core.ids import is_semantic_ref
            linked = {name: name for name in rows[0] if is_semantic_ref(name)}
        sender = registry.get(record.step.method, record.step.method_version).manifest if record else None
        declared = {name: output.model_dump() for name, output in (sender.result_outputs if sender else {}).items()}
        uses.append({"step_id": used, "method": record.step.method if record else None,
                     "hands_on": declared, "link": {"kind": link_kind},
                     "status": record.result.status if record else "not_run", "selections": selections,
                     "rows": len(rows), "linked_columns": linked, "preview": rows[:5]})
    fixed = fixed_parameters(recipe, step)
    from .periods import common, describe, for_run
    unit = run.scope_resolution.get("evaluation_unit") if run.scope_resolution.get("evaluation_week") else None
    periods = {}
    for expression in common(unit):
        try:
            periods[expression] = {"dates": for_run(expression, run.scope_resolution, run.plan.scope), "label": describe(expression)}
        except ValueError:
            continue
    inputs = run.plan.scope.get("inputs") or {}
    pending = pending_agent_selections(run, step, inferred)
    choices = {}
    for name, ref in pending.items():
        producer, output = _agent_output(run, name, ref)
        choices[name] = {"label": ref.label or name, "step_id": ref.step_id, "output": ref.output,
                         "purpose": producer.step.purpose,
                         "target_input": next((key for key, value in step.params.items()
                                               if isinstance(value, dict) and value.get("name") == name), None),
                         "rank_by": output.rank_by, "direction": output.direction,
                         "eligible_groups": len(output.candidates),
                         "candidates": [{"rank": rank, "path": [condition.model_dump(mode="json") for condition in item.path],
                                         "score": item.score} for rank, item in enumerate(output.candidates[:20], start=1)]}
    if manifest.implementation == "skill":
        reference_help = _(
            "For a query Skill, params.filters and params.population constrain every query in the step. "
            "Use an earlier result as a step filter only if the condition belongs in every query. "
            "If one query inspects candidates and another compares their whole groups, use the exact candidate "
            "conditions from the earlier result in the first query's spec.filters. Use the groups returned by that query "
            "in the group comparisons. Preserve the Run scope and all required shared filters."
        )
    else:
        reference_help = _(
            "To narrow this step with an earlier result, put a reference in its condition list: "
            "{\"source\": \"rows\", \"step_id\": \"<id>\", \"column\": \"<linked column>\", \"top\": <n>} or \"rows\": [<row numbers from 0>], "
            "or a declared selection {\"source\": \"step\", ..., \"project\": \"filters\"}. "
            "The server reads the values; never copy them."
        )
    return {
        "reason_code": "AGENT_WIRING_REQUIRED",
        "next_tool": "run_step",
        "step_id": step.id,
        "step_index": index,
        "method": step.method,
        "method_version": manifest.version,
        "method_label": manifest.label or step.method,
        "method_description": manifest.description,
        "instruction": step.purpose,
        "mentioned_fields": step_mentions(step),
        "fixed": {"bindings": step.bindings, "params": {**step.params, **fixed}},
        "open_inputs": {name: _input_spec(name, manifest) for name in open_inputs(step, manifest, fixed)},
        "tables": {table: {"columns": [*spec.measures, *spec.dimensions, *spec.columns],
                           "period_parameter": spec.period_parameter, "filters_parameter": spec.filters_parameter}
                   for table, spec in manifest.data_inputs.items()},
        "uses": uses,
        "periods": periods,
        "runtime_inputs": {name: inputs.get(name) for name in (recipe.inputs if recipe else {})},
        **({"selections": choices, "selection_help": _(
            "For each listed shared selection, submit selection_choices keyed by its name with ascending candidate ranks and a reason. "
            "Use only the verified ranks shown here. The saved choice is reused by later steps in this Recipe Run."
        )} if choices else {}),
        "how": _(
            "Connect the open inputs of this step and call run_step with this step_id and method. "
            "Keep the fixed inputs; omit them or repeat them unchanged. Bind every field the instruction names with @. "
            "Pass each date input as a period expression, {\"source\": \"period\", \"expression\": \"period - 1\"}; "
            "periods lists common ones with their dates; period ± n counts the Run period's own length (months for whole months) and before Nw is the N weeks just before it. "
        ) + " " + reference_help + " " + _(
            "A Recipe line only makes the earlier result available. It does not choose a row, apply a filter or specify a count. Use the step instruction, the available outputs and the receiving table's fields to decide whether a filter is needed. "
            "Prefer a declared selection when its criteria match the instruction. Check the exact catalog field and grain before using any result as a filter. Matching display labels alone cannot establish a match. "
            "If a filter is unnecessary or unsupported, read the result as context and say so in the step purpose. "
            "Use get_method for the full contract. If the step cannot be connected, report the stop in complete_run instead of guessing."
        ),
    }


def _strings(value: Any, found: set[str]) -> None:
    if isinstance(value, str):
        found.add(value)
    elif isinstance(value, dict):
        for item in value.values():
            _strings(item, found)
    elif isinstance(value, list):
        for item in value:
            _strings(item, found)


def wire(run, request: dict[str, Any], saved: PlanStep, submitted: PlanStep, manifest,
         inferred: dict[str, StepSelectionSource] | None = None) -> PlanStep:
    """The agent's inputs merged into the saved step, after the checks above."""
    if submitted.method != saved.method or (submitted.method_version and submitted.method_version != manifest.version):
        raise InvalidBinding(_("This Recipe step runs {method}. Connect its inputs instead of choosing another Method.",
                               method=saved.method), step_id=saved.id)
    fixed = fixed_parameters(run.recipe_snapshot, saved)
    bindings, params = dict(submitted.bindings), dict(submitted.params)
    for section, given, kept in (("bindings", bindings, saved.bindings), ("params", params, {**saved.params, **fixed})):
        for name, value in kept.items():
            if name in given and given[name] != value:
                raise InvalidBinding(_("{name} is fixed by the Recipe. Leave it out or keep its value.", name=name),
                                     field=f"{section}.{name}")
            given[name] = value
    # Dates become period expressions so the choice can be pinned and reused on the next Run (ADR-156).
    from .periods import for_run, matching, ref as period_ref, valid as valid_period
    unit = run.scope_resolution.get("evaluation_unit") if run.scope_resolution.get("evaluation_week") else None
    names = {**{name: run.plan.scope.get("inputs", {}).get(name) for name in (run.recipe_snapshot.inputs if run.recipe_snapshot else {})}}
    for name, spec in manifest.parameters.items():
        value = params.get(name)
        if spec.type != "date_range" or value is None or name in saved.params:
            continue
        if isinstance(value, dict) and value.get("source") == "input" and value.get("name") in names:
            continue
        if isinstance(value, dict) and value.get("source") == "period":
            expression = value.get("expression")
            try:
                if not isinstance(expression, str) or not valid_period(expression):
                    raise ValueError(expression)
                for_run(expression, run.scope_resolution, run.plan.scope)
            except ValueError:
                raise InvalidBinding(_("Write {name} as a period expression such as period, period - 1 or before 8w.", name=name),
                                     field=f"params.{name}") from None
            params[name] = period_ref(expression)
            continue
        expression = matching(value, run.scope_resolution, run.plan.scope, unit)
        if expression is None:
            raise InvalidBinding(_("Write {name} as a period expression such as period, period - 1 or before 8w.", name=name),
                                 field=f"params.{name}")
        params[name] = period_ref(expression)
    found: set[str] = set()
    selections = run.recipe_snapshot.selections if run.recipe_snapshot else {}
    aliases = run.recipe_invocation.step_id_map if run.recipe_invocation else {}
    if selection_names([bindings, params]) - set(selections) - set(inferred or {}):
        raise InvalidBinding(_("Use a shared selection connected to this step."))
    references(bindings, found, selections, aliases)
    references(params, found, selections, aliases)
    allowed = {item["step_id"] for item in request.get("uses") or []}
    if found - allowed:
        raise InvalidBinding(_("This step reads only the results its Recipe connects: {steps}.",
                               steps=", ".join(sorted(allowed)) or "-"), steps=sorted(found - allowed))
    if manifest.implementation != "skill":
        used: set[str] = set()
        _strings({**bindings, **params}, used)
        named = {short(value) for value in used}
        missing = [field for field in mentions(saved.purpose) if field not in named]
        missing.extend(short(ref) for ref in saved.field_refs or [] if ref not in used)
        if missing:
            raise InvalidBinding(_("The instruction names {fields}. Use them in this step's inputs.",
                                   fields=", ".join(missing)), fields=missing)
    wired = PlanStep(id=saved.id, method=saved.method, method_version=manifest.version,
                     purpose=saved.purpose or submitted.purpose, purpose_context="procedure",
                     field_refs=saved.field_refs,
                     uses=saved.uses, goal_ids=submitted.goal_ids, bindings=bindings, params=params)
    still_open = open_inputs(wired, manifest)
    if still_open:
        raise InvalidBinding(_("Fill {names} before running this step.", names=", ".join(still_open)), open_inputs=still_open)
    return wired
