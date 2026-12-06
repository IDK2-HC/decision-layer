"""Versioned Recipe authoring, shared by API clients rather than owned by the Web."""
from __future__ import annotations
from ..semantic.provider import Credentials, SemanticProvider
from ..core.errors import UnknownSemanticObject
from ..core.ids import is_semantic_ref

from graphlib import CycleError, TopologicalSorter
import re
from ..i18n import _
from typing import Any

from ..core.errors import DecisionLayerError
from ..core.models import NamedSelectionSource, Recipe, SemanticScope, RuntimeInputSource, StepRowsSource, StepSelectionSource
from ..runs.expressions import is_dynamic
from ..methods import registry
from ..methods import InvalidBinding


class RecipeEditError(DecisionLayerError):
    code = "INVALID_RECIPE_EDIT"
    http_status = 422


class RecipeConflict(DecisionLayerError):
    code = "RECIPE_VERSION_CONFLICT"
    http_status = 409


def _invalid(message: str, field: str) -> RecipeEditError:
    return RecipeEditError(_(message), field=field)


def refuse_retired(recipe: Recipe, registry=registry) -> None:
    """New Recipe versions cannot use a retired tool; stored versions still load (ADR-168)."""
    for index, step in enumerate(recipe.steps):
        if registry.is_archived(step.method):
            raise RecipeEditError(_("This Method is archived. Choose a current Method."), field=f"steps[{index}].method")
        try:
            replacement = registry.get(step.method).manifest.retired_by
        except InvalidBinding:
            continue
        if replacement:
            label = registry.get(replacement).manifest.label or replacement
            raise RecipeEditError(_("This tool was retired. Use {replacement} instead.", replacement=label),
                                  field=f"steps[{index}].method")


def validate_recipe(recipe: Recipe, registry=registry, *, allow_uninstalled_versions: bool = False) -> None:
    from ..runs.inventory_gate import inventory_check, validate_inventory_recipe

    try:
        validate_inventory_recipe(recipe)
    except ValueError as error:
        raise RecipeEditError(str(error), field="validators") from error

    def installed_manifest(name, version=None):
        try:
            registry.get(name, version)
        except InvalidBinding:
            if allow_uninstalled_versions:
                return None  # Read stored structure without substituting a different implementation.
            raise
        manifest = registry.plannable(name, version).manifest
        if manifest.space and manifest.space != recipe.space:
            raise _invalid("A Recipe must use Skills from its own space.", "space")
        return manifest
    if gate := inventory_check(recipe):
        step = next(step for step in recipe.steps if step.id == gate.step_id)
        manifest = installed_manifest(step.method, step.method_version)
        if manifest and manifest.implementation != "python":
            raise RecipeEditError(_("The inventory coverage check needs a Python Method that returns a table."), field="validators")

    for index, ref in enumerate(recipe.guides):
        try:
            guide = registry.get(ref.name, ref.version)
        except InvalidBinding:
            if allow_uninstalled_versions:
                continue
            raise _invalid("Choose an installed Skill version.", f"guides[{index}]") from None
        group = guide.manifest.space or getattr(guide, "definition_group", None)
        if guide.manifest.implementation != "skill" or (group and group != recipe.space):
            raise _invalid("Choose a Skill available to this Recipe's team.", f"guides[{index}]")
    if recipe.answer:
        try:
            answer = registry.get(recipe.answer.method, recipe.answer.version)
        except InvalidBinding:
            if not allow_uninstalled_versions:
                raise _invalid("Choose an installed Skill for the answer.", "answer.method") from None
        else:
            group = answer.manifest.space or getattr(answer, "definition_group", None)
            if answer.manifest.implementation != "skill" or (group and group != recipe.space):
                raise _invalid("The answer must be a Skill available to this Recipe's team.", "answer.method")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}", recipe.name):
        raise _invalid("Recipe name must contain only letters, numbers, underscores or hyphens.", "name")
    if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", recipe.version):
        raise _invalid("Recipe version must be major.minor.patch.", "version")
    if recipe.limits.max_steps < max(1, len(recipe.steps)) or recipe.limits.max_queries < 1:
        raise _invalid("The step/query budget must cover the configured steps.", "limits")
    if recipe.mode == "investigation" and recipe.steps:
        raise _invalid("Investigation Recipes declare allowed methods, not automatic steps.", "steps")
    if not recipe.semantic_scope.primary_metric:
        from .routing import semantic_refs
        manifests = [installed_manifest(step.method, step.method_version) for step in recipe.steps]
        from .wiring import open_inputs, recipe_mentions
        open_steps = [bool(manifest and open_inputs(step, manifest)) for step, manifest in zip(recipe.steps, manifests)]
        invalid = any(
            (manifest is None and not allow_uninstalled_versions)
            or (manifest and not is_open and (not manifest.source_free or manifest.requires_period or manifest.roles))
            or step.bindings for step, manifest, is_open in zip(recipe.steps, manifests, open_steps)
        )
        # Steps the AI connects take their metrics from the fields the Recipe names with @ (ADR-154).
        if recipe.mode == "pipeline" and any(open_steps) and not recipe.validators:
            if not recipe_mentions(recipe) and not any(step.bindings for step in recipe.steps):
                raise _invalid("Name the metrics to use with @ in a step's instruction, or fix a step's inputs.",
                               f"steps[{open_steps.index(True)}].purpose")
        elif recipe.mode != "pipeline" or recipe.validators or semantic_refs(recipe.model_dump(mode="json")) or invalid:
            raise _invalid("Choose the primary metric for a semantic analysis.", "semantic_scope.primary_metric")
    previous: set[str] = set()
    previous_outputs: dict[str, list[str] | None] = {}
    if recipe.selections and recipe.mode != "pipeline":
        raise _invalid("Shared selections require sequential steps.", "selections")
    for name, ref in recipe.selections.items():
        try:
            NamedSelectionSource(source="selection", name=name)
        except ValueError as e:
            raise _invalid("Use a valid shared selection name.", f"selections.{name}") from e
        if ref.project != "filters":
            raise _invalid("Shared selections must produce query conditions.", f"selections.{name}")
    for name, spec in recipe.inputs.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", name) or is_dynamic(spec.default):
            raise _invalid("Runtime inputs need a valid name and a literal default.", f"inputs.{name}")
        try:
            registry.input_values({name: spec}, {}, partial=True)
        except InvalidBinding as e:
            raise _invalid(e.message, f"inputs.{name}") from e

    def check_selection(ref: StepSelectionSource, field: str) -> None:
        if ref.step_id not in previous or (previous_outputs.get(ref.step_id) is not None
                and ref.output not in previous_outputs[ref.step_id]):
            raise _invalid("Selection must reference a declared output of an earlier step.", field)

    def expressions(value: Any, field: str, *, allow_named: bool = False) -> None:
        if isinstance(value, dict):
            if value.get("source") == "selection":
                if not allow_named:
                    raise _invalid("Shared selections must go into a condition list.", field)
                try:
                    named = NamedSelectionSource.model_validate(value)
                except ValueError as e:
                    raise _invalid("Use a valid shared selection name.", field) from e
                ref = recipe.selections.get(named.name)
                if ref is None:
                    raise _invalid("Choose a selection declared in the Recipe.", field)
                check_selection(ref, field)
                return
            if value.get("source") == "step":
                try:
                    ref = StepSelectionSource.model_validate(value)
                except ValueError as e:
                    raise _invalid("Invalid previous-step selection reference.", field) from e
                if ref.select == "agent":
                    raise _invalid("Declare agent choices as shared Recipe selections.", field)
                check_selection(ref, field)
                return
            if value.get("source") == "rows":
                try:
                    ref = StepRowsSource.model_validate(value)
                except ValueError as e:
                    raise _invalid("Invalid reference to earlier result rows.", field) from e
                if ref.step_id not in previous:
                    raise _invalid("Rows must come from an earlier step.", field)
                return
            if value.get("source") == "period":
                from .periods import valid as valid_period
                expression = value.get("expression")
                if not isinstance(expression, str) or not valid_period(expression) or set(value) != {"source", "expression"}:
                    raise _invalid("Write the period as period, period - 1, before 8w, period + 1 or today.", field)
                return
            if value.get("source") == "input":
                try:
                    ref = RuntimeInputSource.model_validate(value)
                except ValueError as e:
                    raise _invalid("Invalid runtime input reference.", field) from e
                if ref.name not in recipe.inputs and ref.name not in recipe.periods:
                    raise _invalid("Runtime input must be declared in the Recipe.", field)
                return
            for key, child in value.items():
                expressions(child, f"{field}.{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                expressions(child, f"{field}[{index}]", allow_named=allow_named and isinstance(child, dict))
        elif isinstance(value, str) and value.startswith("$"):
            parts = value.split(".")
            if parts[0] == "$scope" and len(parts) > 1 and parts[1] in SemanticScope.model_fields:
                return
            if parts[0] == "$steps" and len(parts) > 2 and parts[1] in previous:
                return
            raise _invalid(f"Unresolved or forward reference: {value}", field)

    for method in recipe.allowed_methods:
        try:
            installed_manifest(method)
        except InvalidBinding as e:
            raise _invalid(e.message, "allowed_methods") from e
    available = set(recipe.allowed_methods if recipe.mode == "investigation" else (step.method for step in recipe.steps))
    if recipe.result_links:
        if recipe.mode != "investigation" or len(available) != len(recipe.allowed_methods):
            raise _invalid(_("Result links require distinct Methods in an investigation."), "result_links")
        graph = TopologicalSorter()
        targets = set()
        for index, link in enumerate(recipe.result_links):
            field = f"result_links[{index}]"
            if {link.from_method, link.to_method} - available:
                raise _invalid(_("Both linked Methods must belong to the Recipe."), field)
            graph.add(link.to_method, link.from_method)
            target = (link.to_method, link.parameter)
            if target in targets:
                raise _invalid(_("Choose one result source per input."), field)
            targets.add(target)
            source = installed_manifest(link.from_method)
            if source is not None and link.output not in source.selection_outputs:
                raise _invalid(_("The source Method must declare this selection output."), field)
            destination = installed_manifest(link.to_method)
            if destination is not None:
                spec = destination.parameters.get(link.parameter)
                if not spec or spec.type != "filters" or (spec.source_policy and "step" not in spec.source_policy.allowed):
                    raise _invalid(_("Choose a filter input that accepts a previous result."), field)
            policy = recipe.method_parameters.get(link.to_method)
            if policy and (link.parameter in policy.fixed or link.parameter in (policy.runtime_allowed or [])):
                raise _invalid(_("A connected input cannot also be fixed or selected at runtime."), field)
        try:
            graph.prepare()
        except CycleError as e:
            raise _invalid(_("Result links cannot form a cycle."), "result_links") from e
    for method, policy in recipe.method_parameters.items():
        field = f"method_parameters.{method}"
        if method not in available:
            raise _invalid("Parameter policy refers to a Method outside this Recipe.", field)
        versions = {step.method_version for step in recipe.steps if step.method == method} or {None}
        for version in versions:
            manifest = installed_manifest(method, version)
            if manifest is None:
                continue
            for name, value in policy.fixed.items():
                if name not in manifest.parameters:
                    raise _invalid(f"Unknown Method parameter: {name}.", f"{field}.fixed.{name}")
                if is_dynamic(value):
                    raise _invalid("Fixed parameters must be literal values.", f"{field}.fixed.{name}")
                try:
                    registry.resolve_params(method, {name: value}, partial=True, version=version)
                except InvalidBinding as e:
                    raise _invalid(e.message, f"{field}.fixed.{name}") from e
            if policy.runtime_allowed is not None:
                if len(policy.runtime_allowed) != len(set(policy.runtime_allowed)):
                    raise _invalid("Runtime parameter names must be unique.", f"{field}.runtime_allowed")
                for name in policy.runtime_allowed:
                    if name not in manifest.parameters or name in policy.fixed:
                        raise _invalid(f"Parameter cannot be selected at runtime: {name}.", f"{field}.runtime_allowed")
    for i, step in enumerate(recipe.steps):
        if step.exploration or (step.goal_ids and not gate):
            raise _invalid("Run goal links and exploration flags do not belong in reusable Recipe steps.", f"steps[{i}]")
        try:
            manifest = installed_manifest(step.method, step.method_version)
        except InvalidBinding as e:
            raise _invalid(e.message, f"steps[{i}].method") from e
        if step.id and (not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", step.id) or step.id in previous):
            raise _invalid("Use a unique step ID without dots.", f"steps[{i}].id")
        if manifest is None:
            # Storage inspection still checks expression structure and step order.
            # Only execution/authoring requires the removed Method's contract.
            expressions(step.bindings, f"steps[{i}].bindings")
            for key, value in step.params.items():
                expressions(value, f"steps[{i}].params.{key}", allow_named=True)
            if step.id:
                previous.add(step.id)
                previous_outputs[step.id] = None
            continue
        linked_bundles = {}
        for name, spec in manifest.parameters.items():
            expression = step.params.get(name)
            if not spec.result_port or not isinstance(expression, str) or not expression.startswith("$steps."):
                continue
            prefix, source_id, path = (expression.split(".", 2) + ["", ""])[:3]
            source = next((prior for prior in recipe.steps[:i] if prior.id == source_id), None)
            producer = installed_manifest(source.method, source.method_version) if source else None
            port = producer.result_ports.get(spec.result_port) if producer else None
            if not port or port.path != path or spec.type != port.type:
                raise _invalid("Choose a matching output from an earlier step.", f"steps[{i}].params.{name}")
            if spec.result_bundle:
                linked_bundles[spec.result_bundle] = source_id
        for name, spec in manifest.parameters.items():
            if spec.result_bundle in linked_bundles:
                source_id = linked_bundles[spec.result_bundle]
                value = step.params.get(name)
                if not isinstance(value, str) or not value.startswith(f"$steps.{source_id}."):
                    raise _invalid("Use outputs from the same earlier step.", f"steps[{i}].params.{name}")
        if set(step.bindings) - set(manifest.roles) or set(step.params) - set(manifest.parameters):
            unknown = (set(step.bindings) - set(manifest.roles)) | (set(step.params) - set(manifest.parameters))
            key = sorted(unknown)[0]
            section = "bindings" if key in step.bindings else "params"
            raise _invalid(f"Unknown Method input or parameter: {key}.", f"steps[{i}].{section}.{key}")
        groups = {role.exclusive_group for role in manifest.roles.values() if role.exclusive_group}
        for group in groups:
            keys = [key for key, role in manifest.roles.items() if role.exclusive_group == group]
            if sum(bool(step.bindings.get(key)) for key in keys) > 1:
                raise _invalid("Choose exactly one group-splitting semantic field.", f"steps[{i}].bindings.{keys[0]}")
        # An empty required input is left to the AI when the Run reaches this step (ADR-154).
        for sid in step.uses:
            if sid not in previous or sid == step.id or step.uses.count(sid) > 1:
                raise _invalid("A step can use only the results of earlier steps.", f"steps[{i}].uses")
        for key, role in manifest.roles.items():
            value = step.bindings.get(key)
            if isinstance(value, dict) and (value.get("source") == "step" or value.get("source") == "input"):
                raise _invalid("Group selection references belong in Method parameters, not semantic bindings.", f"steps[{i}].bindings.{key}")
        for key, param in manifest.parameters.items():
            value = step.params.get(key, param.default)
            if isinstance(value, dict) and value.get("source") == "period" and param.type != "date_range":
                raise _invalid("A period goes only into a date input.", f"steps[{i}].params.{key}")
            if param.source_policy and isinstance(value, dict) and value.get("source") in ("step", "input") and value["source"] not in param.source_policy.allowed:
                raise _invalid("This input source is not allowed by the Method.", f"steps[{i}].params.{key}")
            if is_dynamic(value):
                allow_named = param.type == "filters" and (not param.source_policy or "step" in param.source_policy.allowed)
                expressions(value, f"steps[{i}].params.{key}", allow_named=allow_named)
                if isinstance(value, dict) and value.get("source") == "step" and not (param.type == "drill_path" and value.get("project", "path") != "filters" or param.type == "filters" and value.get("project") == "filters"):
                    raise _invalid("A group selection requires a group-condition input.", f"steps[{i}].params.{key}")
                if isinstance(value, dict) and value.get("source") == "rows" and param.type != "filters":
                    raise _invalid("Rows of an earlier result go into a condition list.", f"steps[{i}].params.{key}")
                if isinstance(value, list) and any(isinstance(item, dict) and item.get("source") in ("step", "rows") for item in value) and (
                        param.type != "filters" or any(isinstance(item, dict) and item.get("source") == "step" and item.get("project") != "filters" for item in value)):
                    raise _invalid("Earlier-step conditions belong in a condition list.", f"steps[{i}].params.{key}")
                if isinstance(value, dict) and value.get("source") == "input" and (
                        "date_range" if value["name"] in recipe.periods else recipe.inputs[value["name"]].type) != param.type:
                    raise _invalid("Runtime input type does not match the Method parameter.", f"steps[{i}].params.{key}")
                fixed = recipe.method_parameters.get(step.method)
                if fixed and key in fixed.fixed:
                    raise _invalid("A dynamic input conflicts with a fixed parameter.", f"steps[{i}].params.{key}")
                continue
            if value is not None and param.type == "enum" and value not in (param.enum or []):
                raise _invalid(f"Invalid value for {key}.", f"steps[{i}].params.{key}")
            fixed = recipe.method_parameters.get(step.method)
            if fixed and key in fixed.fixed and key in step.params and step.params[key] != fixed.fixed[key]:
                raise _invalid(f"{key} conflicts with the Recipe's fixed value.", f"steps[{i}].params.{key}")
            if key in step.params and not (isinstance(value, str) and value.startswith("$")):
                try:
                    registry.resolve_params(step.method, {key: value}, partial=True, version=step.method_version)
                except InvalidBinding as e:
                    raise _invalid(e.message, f"steps[{i}].params.{key}") from e
        expressions(step.bindings, f"steps[{i}].bindings")
        if step.id:
            previous.add(step.id)
            previous_outputs[step.id] = manifest.selection_outputs

    for name, ref in recipe.selections.items():
        check_selection(ref, f"selections.{name}")



async def check_recipe_semantics(recipe: Recipe, provider: SemanticProvider, creds: Credentials) -> None:
    paths: dict[str, str] = {}

    def collect(value, path: str) -> None:
        if is_semantic_ref(value):
            paths.setdefault(value, path)
        elif isinstance(value, dict):
            for key, child in value.items():
                collect(child, f"{path}.{key}" if path else key)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                collect(child, f"{path}[{index}]")

    collect(recipe.model_dump(mode="json"), "")
    if not paths:
        return
    try:
        resolved = await provider.resolve(sorted(paths), creds)
        for index, pick in enumerate(recipe.semantic_scope.catalog_selections):
            member = next((obj for obj in resolved if obj.ref == pick.ref), None)
            models = (member.metadata.get("catalog_models", []) if member else [])
            if not member or not member.public or not any(item["name"] == pick.model for item in models) or (
                pick.kind != "model" and pick.kind != member.kind
            ):
                raise _invalid("Choose an available model or member from the catalog.", f"semantic_scope.catalog_selections[{index}]")
    except UnknownSemanticObject as error:
        if field := paths.get(error.details.get("ref")):
            error.details["field"] = field
        raise


def derive_scope(recipe: Recipe, registry=registry) -> Recipe:
    """A pipeline's metrics and categories come from what its steps bind, not from a list kept by hand.

    The primary metric stays as authored when a step reads it through `$scope.primary_metric`.
    Otherwise it is the first metric a step binds. Search and access checks use this scope.
    """
    if recipe.mode != "pipeline" or not recipe.steps:
        return recipe
    measures: list[str] = []
    dimensions: list[str] = []
    from .wiring import scope_fields

    fields = scope_fields(recipe.steps)
    for step in recipe.steps:
        try:
            roles = registry.get(step.method, step.method_version).manifest.roles
        except InvalidBinding:
            continue
        for name, value in step.bindings.items():
            for ref in value if isinstance(value, list) else [value]:
                if not isinstance(ref, str):
                    continue
                role = roles.get(name)
                if not role or "://" not in ref or (role.accepted_kinds and len(role.accepted_kinds) > 1):
                    continue
                target = measures if role.kind == "measure" else dimensions
                if ref not in target:
                    target.append(ref)
    authored = recipe.semantic_scope.primary_metric
    primary = authored if ("primary_metric" in fields and authored) else (measures[0] if measures else authored)
    if "related_metrics" in fields:
        measures = list(recipe.semantic_scope.related_metrics)
    if "preferred_dimensions" in fields:
        dimensions = list(recipe.semantic_scope.preferred_dimensions)
    scope = recipe.semantic_scope.model_copy(update={
        "primary_metric": primary,
        "related_metrics": [ref for ref in measures if ref != primary],
        "preferred_dimensions": dimensions,
    })
    return recipe.model_copy(update={"semantic_scope": scope})


def order_steps(recipe: Recipe) -> Recipe:
    """Run order follows the links: a step comes after every step it reads. Unlinked steps keep their order."""
    if recipe.mode != "pipeline" or len(recipe.steps) < 2:
        return recipe
    ids = {step.id for step in recipe.steps if step.id}
    from .wiring import step_uses

    needs = [set(step_uses(step, recipe.selections)) & ids for step in recipe.steps]
    ordered, placed = [], set()
    remaining = list(range(len(recipe.steps)))
    while remaining:
        ready = next((index for index in remaining if needs[index] <= placed), None)
        if ready is None:
            raise _invalid("These steps read each other in a cycle. Remove one of the links.", "steps")
        ordered.append(recipe.steps[ready])
        remaining.remove(ready)
        if recipe.steps[ready].id:
            placed.add(recipe.steps[ready].id)
    return recipe if ordered == recipe.steps else recipe.model_copy(update={"steps": ordered})
