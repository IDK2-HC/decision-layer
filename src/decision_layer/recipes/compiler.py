"""Compile author guidance into the existing, checked Recipe execution model."""

from __future__ import annotations

from importlib.resources import files
import json
import re
from typing import Any

from ..core.errors import DecisionLayerError
from ..core.models import CompiledRecipePlan, DatasetSpec, Filter, PlannedRecipeHandoff, PlanStep, Recipe
from ..i18n import _
from ..methods import InvalidBinding
from ..methods.registry import MethodRegistry
from ..methods.input_contracts import check_query_inputs
from .authoring import derive_scope, validate_recipe
from .drift import RecipeDrift, digest, model_manifest, model_signatures, visible_signatures
from .handoffs import earlier_steps, result_handoffs
from .input_contracts import check_result_sources
from .periods import inline, ref as period_ref
from .routing import semantic_refs
from .wiring import (
    STEP_INSTRUCTION_LIMIT, authored_instruction, fixed_parameters, has_unresolved_mentions, instruction_length,
    instruction_sources, mentions, open_inputs, references, short,
)

_PATTERNS = json.loads(files(__package__).joinpath("compiler_patterns.json").read_text(encoding="utf-8"))


def _whole_part_fix() -> str:
    return _("Use the selected products only to identify their standard parts. "
             "Compare total shipments for those standard parts across the two weeks using the same conditions.")


def method_uses_plain(recipe: Recipe, registry) -> bool:
    methods = [(step.method, step.method_version) for step in recipe.steps]
    methods.extend((name, None) for name in recipe.allowed_methods)
    methods.extend((guide.name, guide.version) for guide in recipe.guides)
    if recipe.answer:
        methods.append((recipe.answer.method, recipe.answer.version))
    for name, version in methods:
        try:
            method = registry.get(name, version)
        except InvalidBinding:
            continue
        if getattr(method, "plain_authoring", False):
            return True
    return False


def natural_recipe(recipe: Recipe, registry) -> bool:
    if recipe.authoring == "natural" or method_uses_plain(recipe, registry):
        return True
    for step in recipe.steps:
        try:
            manifest = registry.get(step.method, step.method_version).manifest
        except InvalidBinding:
            continue
        if (manifest.pair_input or any(table.date_role for table in manifest.data_inputs.values())
            or any(spec.input_contract for values in (manifest.roles, manifest.data_inputs, manifest.parameters)
                   for spec in values.values())):
            return True
    return False


def method_signature(method) -> str:
    snapshot = getattr(method, "source_snapshot", None)
    if snapshot is None and getattr(method, "plain_authoring", False):
        from ..methods.source import capture_source

        snapshot = capture_source(method)
    guide = getattr(method, "guide", None)
    return digest({
        "manifest": method.manifest.model_dump(mode="json", exclude={"retired_by"}),
        "source": [item.sha256 for item in snapshot.files] if snapshot else [],
        "guide": guide.sha256 if guide else None,
    })


def binding_method_signatures(recipe: Recipe, registry) -> dict[str, str]:
    definitions = [(step.method, step.method_version) for step in recipe.steps]
    if recipe.answer:
        definitions.append((recipe.answer.method, recipe.answer.version))
    definitions.extend((guide.name, guide.version) for guide in recipe.guides)
    signatures = {}
    for name, version in definitions:
        method = registry.get(name, version)
        signatures[f"{name}@{method.manifest.version}"] = method_signature(method)
    return signatures


def plan_fingerprint(recipe: Recipe, plan: CompiledRecipePlan) -> str:
    identity = plan.model_dump(mode="json", exclude={"fingerprint"})
    if plan.handoffs is None:
        identity.pop("handoffs")
    return digest({
        "recipe": recipe.model_dump(mode="json", exclude={"compiled_plan", "status"}),
        "plan": identity,
    })


def verify_identity(recipe: Recipe, registry=None) -> None:
    plan = recipe.compiled_plan
    if not plan or plan.fingerprint != plan_fingerprint(recipe, plan):
        raise RecipeDrift(_("This Recipe needs a fresh compile."))
    if registry is not None:
        try:
            signatures = binding_method_signatures(recipe, registry)
        except InvalidBinding:
            raise RecipeDrift(_("A Method used by this Recipe is unavailable. Review its Method versions.")) from None
        if plan.methods != signatures:
            raise RecipeDrift(_("A Method used by this Recipe changed. Review and save a new version."))


def diagnostic(code: str, step: PlanStep | None, message: str, suggestion: str,
               *, excerpt: str | None = None, candidates=None) -> dict:
    return {
        "code": code,
        "step_id": step.id if step else None,
        "message": message,
        "suggestion": suggestion,
        "excerpt": excerpt if excerpt is not None else step.purpose if step else None,
        **({"candidates": candidates} if candidates is not None else {}),
    }


def result(status: str, diagnostics: list[dict], recipe: Recipe | None = None, plan: dict | None = None) -> dict:
    return {
        "status": status,
        "diagnostics": diagnostics,
        "recipe": recipe.model_dump(mode="json") if recipe else None,
        "plan": plan,
    }


def _accepts(name, role, obj, catalog) -> bool:
    try:
        MethodRegistry.check_role(name, role, obj, catalog)
    except InvalidBinding:
        return False
    return True


def _named_choice(name, role, candidates: list, text: str) -> list:
    """A clear prose association can distinguish roles of the same semantic kind."""
    if len(candidates) <= 1:
        return candidates
    labels = "|".join(re.escape(value) for value in {name, role.label} if value)
    return [candidate for candidate in candidates if re.search(
        r"(?:^|[\s,;])(?:" + labels + ")" + _PATTERNS["role_suffix"] + r"\s+@"
        + re.escape(short(candidate.ref)) + r"(?![A-Za-z0-9_])", text, flags=re.I,
    )]


def _period_option(name: str, text: str) -> str | None:
    history = re.search(_PATTERNS["lookback"], text, re.I)
    if any(word in name for word in ("history", "lookback")):
        return f"before {next(item for item in history.groups() if item)}w" if history else None
    if any(word in name for word in ("baseline", "previous", "comparison", "prior")):
        return "period - 1" if re.search(_PATTERNS["comparison"], text, re.I) else None
    if any(word in name for word in ("forecast", "outlook", "next")):
        return "period + 1" if re.search(_PATTERNS["forecast"], text, re.I) else None
    if any(word in name for word in ("snapshot", "as_of", "inventory")):
        return "today" if re.search(_PATTERNS["snapshot"], text, re.I) else None
    if name in {"week", "date_range", "current", "current_period", "period"}:
        return "period" if re.search(_PATTERNS["evaluation"], text, re.I) else None
    return None


def _candidate_roles(method) -> tuple[str, str] | None:
    manifest = method.manifest
    if manifest.implementation != "skill" or not getattr(manifest, "require_matched_comparison", False):
        return None
    for name, parameter in manifest.parameters.items():
        if name != "filters" and parameter.type == "filters" and parameter.required and parameter.semantic_role:
            return name, parameter.semantic_role
    return None


def _whole_part_violation(recipe: Recipe, step: PlanStep, role: str, declared_filters: list[str]) -> str | None:
    member = step.bindings.get(role)
    filters: list[Any] = list(recipe.semantic_scope.required_filters)
    defaults = recipe.method_parameters.get(step.method)
    for name in declared_filters:
        stored = step.params.get(name, (defaults.fixed.get(name) if defaults else []) or [])
        if isinstance(stored, list):
            filters.extend(stored)
        elif name in step.params or (defaults and name in defaults.fixed):
            return step.purpose
    for item in filters:
        if isinstance(item, Filter):
            candidate = item.member
        elif isinstance(item, dict):
            candidate = item.get("member")
        else:
            candidate = None
        if member and member == candidate:
            return step.purpose
    for sentence in re.split(r"(?<=[.!?])\s+|\n", step.purpose or ""):
        whole = re.search(_PATTERNS["whole_group"], sentence, re.I)
        candidate = re.search(_PATTERNS["candidate_condition"], sentence, re.I)
        explained = re.search(_PATTERNS["separate_candidate"], sentence, re.I)
        if whole and candidate and not explained:
            return sentence
    return None


def verify_invocation_filters(recipe: Recipe, registry, filters: list[dict]) -> None:
    if recipe.authoring != "natural":
        return
    members = {Filter.model_validate(value).member for value in filters}
    for step in recipe.steps:
        profile = _candidate_roles(registry.get(step.method, step.method_version))
        if profile and step.bindings.get(profile[1]) in members:
            raise InvalidBinding(_("The current product scope prevents a comparison of total standard-part shipments."),
                                 step_id=step.id)


def _whole_part_shape(spec: DatasetSpec, *, candidate_member: str, part_member: str,
                      metric: str, candidate_values: list | None, current: bool,
                      inherited: list[Filter], previous: list) -> None:
    """Validate effective query shape before Cube executes it."""
    candidate_conditions = [condition for condition in spec.filters if condition.member == candidate_member]
    lookup = candidate_member in spec.dimensions
    if spec.grain != "aggregate" or spec.measures != [metric] or not spec.time or spec.time.granularity:
        raise InvalidBinding(_("Use the bound shipment measure in an aggregate Cube query."))
    additional = [item for item in spec.filters if item not in inherited]
    if lookup:
        if not current or len(spec.dimensions) != 2 or set(spec.dimensions) != {candidate_member, part_member}:
            raise InvalidBinding(_("During the evaluation week, look up only product and standard part together."))
        if (len(candidate_conditions) != 1 or candidate_conditions[0].operator != "equals"
                or not candidate_values or set(candidate_conditions[0].values) != set(candidate_values)):
            raise InvalidBinding(_("Use exactly the products chosen earlier in the product lookup."))
        if any(item.member != candidate_member for item in additional):
            raise InvalidBinding(_("The product lookup accepts only the selected product and the shared Run conditions."))
        return
    if any(item.member == candidate_member for item in inherited) or candidate_conditions:
        raise InvalidBinding(_("A product condition restricts the whole-part comparison.") + " " + _whole_part_fix())
    if spec.dimensions != [part_member]:
        raise InvalidBinding(_("Compare the entire standard part at part grain; keep product grouping in the lookup."))
    if any(item.member != part_member for item in additional):
        raise InvalidBinding(_("Whole-part comparisons accept only the observed parts and shared Run conditions."))
    observed_pairs = set()
    for query in previous:
        if (query.status == "success" and candidate_member in query.spec.dimensions and query.result
                and query.result.primary and query.result.provenance.queries
                and all(item.retrieval_complete is True for item in query.result.provenance.queries)):
            observed_pairs.update((row.get(candidate_member), row.get(part_member)) for row in query.result.primary.data)
    observed_candidates = {product for product, _part in observed_pairs}
    observed_parts = {part for _product, part in observed_pairs}
    if observed_candidates != set(candidate_values or []):
        raise InvalidBinding(_("The complete product lookup must return every earlier candidate first."))
    if len(observed_pairs) != len(observed_candidates):
        raise InvalidBinding(_("Each chosen product needs exactly one observed standard part before comparing a full part."))
    part_filters = [item for item in spec.filters if item.member == part_member and item.operator == "equals"]
    if (len(part_filters) != 1 or part_filters[0].operator != "equals" or not observed_parts
            or None in observed_parts or set(part_filters[0].values) != observed_parts):
        raise InvalidBinding(_("First confirm the chosen products' parts. Compare exactly those observed parts."))
    for comparable in previous:
        if comparable.status == "success" and candidate_member not in comparable.spec.dimensions:
            if comparable.spec.model_dump(exclude={"time": {"date_range"}}) != spec.model_dump(
                exclude={"time": {"date_range"}}
            ):
                raise InvalidBinding(_("The two whole-part comparisons may differ only in their dates."))


def verify_skill_query(record, required_filters: list[Filter], request) -> None:
    """Apply the compiled protected comparison profile to the agent's actual query."""
    manifest = record.skill.manifest
    if not manifest.require_matched_comparison:
        return
    for name, param in manifest.parameters.items():
        if name == "filters" or param.type != "filters" or not param.required or not param.semantic_role:
            continue
        candidate_member = record.step.bindings.get(param.semantic_role)
        dimensions = [record.step.bindings.get(key) for key, value in manifest.roles.items()
                      if value.kind == "dimension" and key != param.semantic_role]
        measures = [record.step.bindings.get(key) for key, value in manifest.roles.items() if value.kind == "measure"]
        dates = [record.step.bindings.get(key) for key, value in manifest.roles.items() if value.kind == "time_dimension"]
        if not candidate_member or len(dimensions) != 1 or len(measures) != 1 or not dimensions[0] or not measures[0]:
            raise InvalidBinding(_("The protected whole-group comparison needs a product, a part and a measure."))
        if dates and (len(dates) != 1 or request.spec.time.dimension != dates[0]):
            raise InvalidBinding(_("Use the date declared by the protected whole-group comparison."))
        candidate = next((Filter.model_validate(item) for item in record.step.params.get(name) or []
                          if item.get("member") == candidate_member and item.get("operator") == "equals"), None)
        _whole_part_shape(request.spec, candidate_member=candidate_member, part_member=dimensions[0], metric=measures[0],
                          candidate_values=candidate.values if candidate else None, current=request.period_role == "current",
                          inherited=required_filters, previous=record.skill.queries)
        return


def _preview_step(step: PlanStep, method) -> dict:
    preview = {
        "id": step.id, "method": step.method, "bindings": step.bindings,
        "periods": {key: value["expression"] for key, value in step.params.items()
                    if isinstance(value, dict) and value.get("source") == "period"},
    }
    if profile := _candidate_roles(method):
        _parameter, candidate = profile
        dimensions = [key for key, role in method.manifest.roles.items() if role.kind == "dimension" and key != candidate]
        if len(dimensions) == 1:
            part = dimensions[0]
            preview["queries"] = [
                {"purpose": _("Identify the selected products' standard parts"),
                 "dimensions": [step.bindings[candidate], step.bindings[part]],
                 "conditions": _("Only products selected in this Run"), "period": _("Evaluation period")},
                *({"purpose": _("Compare total standard-part shipments"), "dimensions": [step.bindings[part]],
                   "conditions": _("Observed standard parts and shared conditions"), "period": period}
                  for period in (_("Evaluation period"), _("Previous period"))),
            ]
    elif method.manifest.data_inputs:
        queries = []
        for table, spec in method.manifest.data_inputs.items():
            dimensions = []
            for role in [*spec.dimensions, *(name for name, col in spec.columns.items() if col.kind != "measure")]:
                field = step.bindings.get(role)
                dimensions.extend(field if isinstance(field, list) else [field] if field else [])
            condition = _("Shared conditions and verified values from earlier steps") if spec.filters_parameter else _("Shared conditions")
            queries.append({"purpose": spec.label or table, "dimensions": dimensions, "conditions": condition,
                            "period": preview["periods"].get(spec.period_parameter, _("Run period"))})
        preview["queries"] = queries
    return preview


def _clean_routing(recipe: Recipe):
    def unique(values):
        return list(dict.fromkeys(text.strip() for text in values if text.strip()))

    routing = recipe.routing
    objective = routing.objective.strip()
    description = recipe.description.strip()
    if objective == description and not recipe.origin_runs:
        objective = ""
    return routing.model_copy(update={
        "objective": objective,
        "use_for": unique(routing.use_for),
        "do_not_use_for": unique(routing.do_not_use_for),
    })


def _written_sources(recipe: Recipe, step: PlanStep) -> set[str]:
    used: set[str] = set()
    references([step.bindings, step.params, fixed_parameters(recipe, step)], used, recipe.selections)
    return used


async def compile_recipe(recipe: Recipe, registry, provider, credentials, *, catalog=None) -> dict:
    """Accept canonical candidates from a client or infer unambiguous binds from mentions."""
    if recipe.mode != "pipeline":
        return result("blocked", [diagnostic("NATURAL_RECIPE_NEEDS_STEPS", None,
                                             _("Natural-language Recipes need ordered steps."),
                                             _("Put the Methods in order and describe what each one should do."))])
    recipe = recipe.model_copy(deep=True, update={"authoring": "natural", "compiled_plan": None, "routing": _clean_routing(recipe)})
    recipe = inline(recipe)
    if catalog is None:
        refresh = getattr(provider, "refresh_catalog", None) or provider.discover
        catalog = await refresh(credentials)
    by_ref = {item.ref: item for item in catalog.objects if item.public}
    by_name: dict[str, list] = {}
    for item in by_ref.values():
        by_name.setdefault(short(item.ref) or "", []).append(item)

    blocked, unresolved, steps = [], [], []
    for index, base in enumerate(recipe.steps):
        step = base.model_copy(update={"id": base.id or f"step_{index + 1}"})
        try:
            method = registry.plannable(step.method, step.method_version)
        except DecisionLayerError:
            blocked.append(diagnostic("METHOD_UNAVAILABLE", step, _("The selected Method is unavailable."),
                                      _("Choose a published Method that your team can use.")))
            steps.append(step)
            continue
        manifest = method.manifest
        text = authored_instruction(step.purpose)
        if instruction_length(text, lambda token: len(by_name.get(token, ())) == 1) > STEP_INSTRUCTION_LIMIT:
            blocked.append(diagnostic("INSTRUCTION_TOO_LONG", step, _("Step instructions may contain up to 3,000 text characters"),
                                      _("Shorten the step instruction or select the exact Cube field.")))
            steps.append(step)
            continue
        sources = instruction_sources(step.purpose)
        if sources is not None:
            earlier = {sid for sid, _prior in earlier_steps(recipe, index)}
            if set(sources) - earlier:
                blocked.append(diagnostic(
                    "HANDOFF_SOURCE_NOT_EARLIER", step,
                    _("Choose a result from an earlier step."),
                    _("Reconnect this step to a step above it."),
                ))
            if _written_sources(recipe, step) - set(sources):
                blocked.append(diagnostic(
                    "HANDOFF_INPUT_CONFLICT", step,
                    _("The written inputs read an earlier result excluded by this instruction."),
                    _("Change the source step or remove its result from this instruction."),
                ))
            step = step.model_copy(update={"uses": []})
        if not text.strip():
            unresolved.append(diagnostic("INSTRUCTION_MISSING", step, _("Describe what this step should do."),
                                         _("Write the calculation, the records it should read and any period comparison.")))
        bindings, params = dict(step.bindings), dict(step.params)
        selected = {}
        for token in mentions(text):
            matches = by_name.get(token, [])
            if len(matches) == 1:
                selected[matches[0].ref] = matches[0]
            else:
                blocked.append(diagnostic("MEMBER_UNAVAILABLE", step, _("@{field} is unavailable to you.", field=token),
                                          _("Use the @ menu to choose an available Cube field."), excerpt=f"@{token}"))
        for ref in step.field_refs or []:
            if ref in by_ref:
                selected[ref] = by_ref[ref]
            else:
                blocked.append(diagnostic("MEMBER_UNAVAILABLE", step, _("A selected field is unavailable."),
                                          _("Choose a visible Cube field.")))
        if has_unresolved_mentions(text):
            unresolved.append(diagnostic("MEMBER_NEEDS_EXACT_REFERENCE", step, _("Choose the exact Cube field for the @ mention."),
                                         _("Select the field from autocomplete so the instruction stores its exact name.")))
        already_used = {value for raw in bindings.values() for value in (raw if isinstance(raw, list) else [raw])
                        if isinstance(value, str)}
        explicit_roles = {spec.date_role for spec in manifest.data_inputs.values() if spec.date_role}
        if manifest.pair_input:
            explicit_roles.add(manifest.pair_input.date_lookup_role)
        for name, role in manifest.roles.items():
            if bindings.get(name):
                input_values = bindings[name] if isinstance(bindings[name], list) else [bindings[name]]
                bad = [value for value in input_values if not isinstance(value, str) or value not in by_ref
                       or not _accepts(name, role, by_ref[value], catalog)]
                if bad:
                    blocked.append(diagnostic("MEMBER_ROLE_MISMATCH", step,
                                              _("The field connected to {role} does not meet its required kind.", role=_(role.label) or name),
                                              _("Use @ to choose an available field with the required grain and kind.")))
                continue
            if name in explicit_roles:
                unresolved.append(diagnostic("BINDING_REQUIRED", step,
                                             _("Choose the field for {role}.", role=_(role.label) or name),
                                             _("Connect this input to a visible Cube field.")))
                continue
            if not role.required and not selected:
                continue
            eligible = [item for item in selected.values() if _accepts(name, role, item, catalog)
                        and item.ref not in already_used]
            named = _named_choice(name, role, eligible, text)
            choice = named if named else eligible if role.multiple else []
            if len(choice) == 1 or role.multiple and choice:
                values = [item.ref for item in choice]
                bindings[name] = values if role.multiple else values[0]
                already_used.update(values)
            elif role.required:
                options = [{"label": item.title, "ref": item.ref} for item in eligible]
                unresolved.append(diagnostic("BINDING_AMBIGUOUS" if options else "BINDING_REQUIRED", step,
                                             _("Choose the field for {role}.", role=_(role.label) or name),
                                             (_("State the role explicitly with wording like ‘{role} uses @{field}’.",
                                                role=_(role.label) or name, field=short(eligible[0].ref))
                                              if options else _("Use the @ menu to choose the Cube field this step reads.")),
                                             candidates=options))
        for name, spec in manifest.parameters.items():
            if spec.type == "date_range" and name not in params and (expression := _period_option(name, text)):
                params[name] = period_ref(expression)
            if spec.result_port and spec.type == "table":
                supplied = params.get(name, fixed_parameters(recipe, step).get(name))
                if supplied is not None and (not isinstance(supplied, str) or not supplied.startswith("$steps.")):
                    blocked.append(diagnostic("RESULT_ROWS_MUST_STAY_PAIRED", step,
                                              _("Use the verified row pairs from the earlier step as they are."),
                                              _("Specify that the query uses the product and customer pairs from the earlier step.")))
        step = step.model_copy(update={"method_version": manifest.version, "bindings": bindings, "params": params})
        declared_filter_parameters = [name for name, spec in manifest.parameters.items() if spec.type == "filters"]
        if candidate := _candidate_roles(method):
            key, role = candidate
            if contamination := _whole_part_violation(recipe, step, role,
                                                     [name for name in declared_filter_parameters if name != key]):
                blocked.append(diagnostic("WHOLE_GROUP_CANDIDATE_FILTER", step,
                                          _("The product condition would restrict the whole-part comparison to some products."),
                                          _whole_part_fix(), excerpt=contamination))
        fixed_filters = [condition for name in declared_filter_parameters if isinstance(params.get(name), list)
                         for condition in params[name] if isinstance(condition, dict) and condition.get("member")]
        used = {value for raw in bindings.values() for value in (raw if isinstance(raw, list) else [raw])
                if isinstance(value, str)}
        used.update(condition["member"] for condition in fixed_filters)
        unused = set(selected) - used
        if unused:
            unresolved.append(diagnostic("UNUSED_MENTION", step,
                                         _("Some fields named in the instruction are not connected to this Method."),
                                         _("Keep the fields this step reads, or use them in its calculation or condition."),
                                         candidates=[{"label": by_ref[item].title, "ref": item} for item in sorted(unused)]))
        steps.append(step)

    answer = recipe.answer
    if answer:
        try:
            answer_version = registry.get(answer.method, answer.version).manifest.version
            answer = answer.model_copy(update={"version": answer_version})
        except DecisionLayerError:
            blocked.append(diagnostic("ANSWER_UNAVAILABLE", None, _("The answer Skill is unavailable."),
                                      _("Choose a published Skill your team can access.")))

    recipe = derive_scope(recipe.model_copy(update={"steps": steps, "answer": answer}), registry)
    if blocked or unresolved:
        return result("blocked" if blocked else "needs_input", [*blocked, *unresolved])
    try:
        validate_recipe(recipe, registry=registry)
        handoffs = result_handoffs(recipe, registry)
        handoffs.extend(check_result_sources(recipe, registry, catalog, handoffs))
        for step in steps:
            chosen = instruction_sources(step.purpose)
            linked_sources = {item["from_step_id"] for item in handoffs if item["to_step_id"] == step.id}
            if chosen and set(chosen) - linked_sources - _written_sources(recipe, step):
                unresolved.append(diagnostic(
                    "HANDOFF_INPUT_UNRESOLVED", step,
                    _("This Method has no compatible input for a selected earlier result."),
                    _("Change the source step or remove its result from this instruction."),
                ))
            method = registry.get(step.method, step.method_version)
            linked = {item["target_input"] for item in handoffs if item["to_step_id"] == step.id}
            remaining = set(open_inputs(step, method.manifest, fixed_parameters(recipe, step))) - linked
            if not remaining:
                check_query_inputs(method.manifest, step.bindings, catalog)
            if remaining:
                labels = [method.manifest.parameters[name].label or name if name in method.manifest.parameters else name
                          for name in sorted(remaining)]
                unresolved.append(diagnostic("REQUIRED_INPUT_UNRESOLVED", step,
                                             _("Explain the source of these inputs: {inputs}", inputs=", ".join(labels)),
                                             _("Name the period, value or earlier result this step should use.")))
        if unresolved:
            return result("needs_input", unresolved)
        refs = set(semantic_refs(recipe.model_dump(mode="json")))
        # Freeze the model's selected date for each input even when the author
        # named it through its measure instead of spelling it twice.
        refs.update(by_ref[ref].time_dimension for ref in list(refs)
                    if ref in by_ref and by_ref[ref].time_dimension)
        signatures = visible_signatures(catalog, refs)
        if len(signatures) != len(refs):
            raise RecipeDrift(_("A field or date dependency is unavailable. Choose a visible Cube field."))
        model = model_manifest()
        plan = CompiledRecipePlan(fingerprint="", methods=binding_method_signatures(recipe, registry),
                                  semantic_members=signatures, model_members=model_signatures(refs, model),
                                  model_revision=model["revision"] if model else None,
                                  handoffs=[PlannedRecipeHandoff.model_validate(item) for item in handoffs])
        plan = plan.model_copy(update={"fingerprint": plan_fingerprint(recipe, plan)})
        recipe = recipe.model_copy(update={"compiled_plan": plan})
        return result("valid", [], recipe, {
            "fingerprint": plan.fingerprint,
            "model_verification": "definition" if plan.model_members is not None else "metadata_only",
            "model_revision": plan.model_revision,
            "steps": [_preview_step(step, registry.get(step.method, step.method_version)) for step in steps],
            "handoffs": handoffs,
        })
    except DecisionLayerError as error:
        field = error.details.get("field") or ""
        match = re.match(r"steps\[(\d+)\]", field)
        step = steps[int(match[1])] if match and int(match[1]) < len(steps) else None
        return result("blocked", [diagnostic(error.code, step, error.message,
                                             _("Adjust the step's instruction or field selection and compile again."))])
