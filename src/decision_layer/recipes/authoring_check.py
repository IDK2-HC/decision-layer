"""Check an exact authoring proposal against a request-local Method registry."""

from graphlib import CycleError, TopologicalSorter
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
import yaml

from ..core.errors import DecisionLayerError
from ..core.ids import SemanticRefStr
from ..core.models import Recipe
from ..methods.assets import AssetConflict, MethodWriteRequest, inspect_source, suggested_methods
from ..methods.skills import _skill_document
from ..service import ScopeIn
from ..spaces.models import can_read
from .compiler import compile_recipe, method_signature
from .drift import RecipeDrift, digest, review_catalog, verify_catalog_review
from .loader import UnknownRecipe


class MethodProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=80)
    method: dict
    required_semantic_refs: list[SemanticRefStr] = Field(default_factory=list, max_length=100)


class AuthoringCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    methods: list[MethodProposal] = Field(default_factory=list, max_length=12)
    recipe: Recipe | None = None
    base_version: str | None = None
    scope: ScopeIn | None = None
    phase: Literal["flow", "before_save"] = "flow"
    format: Literal["mermaid", "text"] = "mermaid"
    source: Literal["all", "recipe", "method", "guide"] | None = None
    source_index: int | None = Field(default=None, ge=1, le=12)
    expected_review_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def check_request(self):
        if not self.methods and self.recipe is None:
            raise ValueError("Supply at least one Method or one Recipe.")
        if self.recipe is None and (self.base_version is not None or self.scope is not None):
            raise ValueError("A Recipe is required with a Recipe base or scope.")
        if ((self.source in {"method", "guide"}) != (self.source_index is not None)
                or (self.source_index is not None and self.source_index > len(self.methods))
                or (self.source == "recipe" and self.recipe is None)):
            raise ValueError("Select the exact file to open.")
        if self.source and (self.phase != "before_save" or not self.expected_review_sha256):
            raise ValueError("Open source only from an exact checked publication copy.")
        return self


_FLOW_METHOD_FIELDS = (
    "version", "base_version", "revision", "implementation", "label", "description", "space", "authoring",
    "data_inputs", "content", "skill_markdown", "reviewed", "note",
)


def compact_flow(proposal, managed_spaces):
    """Normalize the MCP's read-only sketch; the publication interface remains exact."""
    raw = dict(proposal)
    if raw.get("phase", "flow") not in {"flow", "review"}:
        return raw
    raw["phase"] = "flow"
    requested_space = raw.pop("space", None)
    space_alias = raw.pop("space_id", None)
    if requested_space and space_alias and requested_space != space_alias:
        raise ValueError("Conflicting proposal spaces.")
    requested_space = requested_space or space_alias
    inferred_space = next(iter(managed_spaces)) if len(managed_spaces) == 1 else None
    recipe = raw.get("recipe")
    if isinstance(recipe, dict):
        recipe = dict(recipe)
        if requested_space and recipe.get("space") not in (None, requested_space):
            raise ValueError("Conflicting proposal and Recipe spaces.")
        if "space" not in recipe and (requested_space or inferred_space):
            recipe["space"] = requested_space or inferred_space
        recipe.setdefault("mode", "pipeline")
        if raw.get("base_version") is None:
            recipe.setdefault("version", "0.1.0")
        if title := recipe.get("title"):
            recipe.setdefault("description", title)
        raw["recipe"] = recipe
    team = (recipe or {}).get("space") if isinstance(recipe, dict) else requested_space or inferred_space
    methods = raw.get("methods")
    if not isinstance(methods, list):
        return raw
    normalized = []
    for item in methods:
        if not isinstance(item, dict):
            normalized.append(item)
            continue
        item = dict(item)
        if "method" not in item:
            candidate = {key: item.pop(key) for key in _FLOW_METHOD_FIELDS if key in item}
            kind = item.pop("kind", None)
            if kind is not None and "implementation" not in candidate:
                candidate["implementation"] = "skill" if kind in ("query_skill", "query") else kind
            body = item.pop("body", None)
            if body and isinstance(body, str) and "content" not in candidate and "skill_markdown" not in candidate:
                if candidate.get("implementation", "skill") == "skill":
                    candidate["implementation"] = "skill"
                    if candidate.get("base_version") is None:
                        candidate.setdefault("version", "0.1.0")
                    header = {"name": item.get("name"), "version": candidate.get("version"),
                              "description": candidate.get("description") or candidate.get("label"),
                              "query_execution": True}
                    if candidate.get("label"):
                        header["label"] = candidate["label"]
                    for key in ("roles", "parameters", "outputs", "require_matched_comparison", "suggested_methods"):
                        if key in item:
                            header[key] = item.pop(key)
                    candidate["content"] = "---\n" + yaml.safe_dump(header, sort_keys=False, allow_unicode=True) + "---\n" + body
                else:
                    item["body"] = body
            item["method"] = candidate
        if isinstance(item["method"], dict):
            candidate = dict(item["method"])
            if "space" not in candidate and team:
                candidate["space"] = team
            if candidate.get("implementation") == "skill" and not candidate.get("content") and candidate.get("skill_markdown"):
                candidate["content"] = candidate.pop("skill_markdown")
            if "version" not in candidate and candidate.get("base_version") is None:
                text = candidate.get("content") if candidate.get("implementation") == "skill" else candidate.get("skill_markdown")
                try:
                    header, _body = _skill_document(text if isinstance(text, str) else "")
                except ValueError:
                    header = {}
                candidate["version"] = header.get("version", "0.1.0")
            item["method"] = candidate
        normalized.append(item)
    raw["methods"] = normalized
    return raw


def issue(code, *, method=None, step=None, path=None, fix=None):
    return {key: value for key, value in (("code", code), ("method", method), ("step", step),
                                         ("path", path), ("fix", fix)) if value is not None}


def schema_issues(error, index, *, header=False):
    locations = {"version", "name", "content", "skill_markdown", "implementation", "description",
                 "data_inputs", "parameters", "roles", "outputs", "comparison", "type", "base_version"}
    return [issue("METHOD_DECLARATION_INVALID", method=index,
                  path=".".join([*(["header"] if header else ["method"]),
                                 *(part for part in entry["loc"] if part in locations)]),
                  fix="correct_declared_field")
            for entry in error.errors(include_input=False, include_context=False, include_url=False)]


def exact_source(assets, name, req):
    """Prepare a new candidate or recognize an exact, already-published retry."""
    current = assets.registry._methods.get(name)
    history = next((entry for entry in assets.history(name) if entry["version"] == req.version), None)
    if current and history and current.manifest.version == req.version and not current.manifest.retired_by:
        keys = ("content", "implementation", "base_version", "space", "authoring", "skill_markdown", "label",
                "description", "data_inputs")
        supplied = req.model_dump(mode="json", include=set(keys), exclude_unset=True)
        identity = {key: history.get(key) for key in keys}
        if any(identity[key] != value for key, value in supplied.items()) or req.base_version != identity["base_version"]:
            raise AssetConflict("An installed version differs from the publication copy.")
        return history, current, "published"
    if history or (name, req.version) in assets.registry._versions:
        raise AssetConflict("Published versions are immutable.")
    value, current, _draft = assets.source_proposal(name, req)
    method = inspect_source(value, base=getattr(current, "registration", None))
    # This call captures the exact source snapshot before computing signatures.
    return value, method, "ready"


def _write_request(req, value, signature):
    fields = ("base_version", "version", "content", "implementation", "space", "authoring",
              "skill_markdown", "data_inputs")
    return {
        **{field: value[field] for field in fields if field in value},
        "revision": req.revision,
        "note": req.note,
        "expected_definition_sha256": signature,
    }


def _visible_refs(catalog):
    return {item.ref: item for item in catalog.objects if item.public}


async def check_authoring(req, *, assets, recipes, provider, creds, authorize_method, authorize_recipe, caller, method_allowed=lambda name: True):
    """Compile without validating Python by import, publishing, querying, or making a Run."""
    from .authoring_review import render_review

    diagnostics, notices = [], []
    definitions, ready = {}, {}
    with assets.lock:
        registry = assets.registry.copy(visible=lambda item: can_read(caller, item.manifest.space)
                                                and method_allowed(item.manifest.name))
        seen = set()
        for index, proposal in enumerate(req.methods, 1):
            name = proposal.name
            if not re.fullmatch(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*", name):
                diagnostics.append(issue("METHOD_NAME_INVALID", method=index, path="name", fix="use_namespace_and_name"))
                continue
            if not method_allowed(name):
                diagnostics.append(issue("METHOD_CHECK_UNAVAILABLE", method=index))
                continue
            try:
                declaration = MethodWriteRequest.model_validate(proposal.method)
            except ValidationError as error:
                diagnostics.extend(schema_issues(error, index))
                continue
            if name in seen:
                diagnostics.append(issue("METHOD_DUPLICATE", method=index))
                continue
            seen.add(name)
            try:
                actual = assets.registry._methods.get(name)
                prior = (assets.draft(name) or assets._legacy_publication(name)) if actual is None else None
                space = actual.manifest.space if actual else prior.get("space") if prior else declaration.space
                authorize_method(space, execute=req.phase == "before_save" and declaration.implementation == "python")
                if req.recipe and space != req.recipe.space:
                    diagnostics.append(issue("METHOD_SPACE_MISMATCH", method=index))
                    continue
                version, method, status = exact_source(assets, name, declaration)
                signature = method_signature(method)
                if declaration.expected_definition_sha256 and declaration.expected_definition_sha256 != signature:
                    raise AssetConflict("The checked Method differs from the reviewed definition.")
                if status == "ready":
                    registry.register(method)
                definitions[name] = index, status, method, signature
                ready[index] = _write_request(declaration, version, signature)
            except AssetConflict:
                diagnostics.append(issue("METHOD_VERSION_CONFLICT", method=index))
            except SyntaxError:
                diagnostics.append(issue("METHOD_SYNTAX_INVALID", method=index, path="method.py", fix="correct_python_syntax"))
            except ValidationError as error:
                diagnostics.extend(schema_issues(error, index, header=True))
            except (ValueError, TypeError) as error:
                if str(error) == "Matched comparisons require a query Skill with a comparison date range":
                    diagnostics.append(issue("METHOD_COMPARISON_INVALID", method=index, path="header.parameters.comparison",
                                             fix="declare_comparison_date_range"))
                elif "name/version must match" in str(error):
                    diagnostics.append(issue("METHOD_IDENTITY_MISMATCH", method=index, path="header.version",
                                             fix="match_publication_identity"))
                else:
                    diagnostics.append(issue("METHOD_SOURCE_INVALID", method=index, path="source", fix="correct_source_declaration"))
            except DecisionLayerError:
                diagnostics.append(issue("METHOD_CHECK_UNAVAILABLE", method=index))

    order = TopologicalSorter()
    for index, status, method, signature in definitions.values():
        name = method.manifest.name
        dependencies = suggested_methods(method)
        order.add(index, *(definitions[dependency][0] for dependency in dependencies if dependency in definitions))
        for dependency in dependencies:
            try:
                registry.plannable(dependency)
            except DecisionLayerError:
                diagnostics.append(issue("METHOD_DEPENDENCY_UNAVAILABLE", method=index))
    try:
        publication_order = list(order.static_order())
    except CycleError:
        diagnostics.append(issue("METHOD_DEPENDENCY_CYCLE"))
        publication_order = []

    recipe = req.recipe
    base, compiled, current = None, None, None
    retry = False
    if recipe:
        authorize_recipe(recipe.space, publish=req.phase == "before_save")
        try:
            current = recipes.get(recipe.name)
        except UnknownRecipe:
            pass
        if current:
            authorize_recipe(current.space, publish=req.phase == "before_save")
        retry = bool(current and current.version == recipe.version and current.compiled_plan and current.space == recipe.space
                 and current.version != req.base_version)
        if retry and req.base_version:
            try:
                base = recipes.get(recipe.name, req.base_version)
            except UnknownRecipe:
                diagnostics.append(issue("RECIPE_VERSION_CONFLICT"))
            else:
                authorize_recipe(base.space, publish=req.phase == "before_save")
        elif not retry:
            base = current
            if (current.version if current else None) != req.base_version or (
                    current and current.space != recipe.space):
                diagnostics.append(issue("RECIPE_VERSION_CONFLICT"))
            elif recipe.version != recipes.next_version(recipe.name, recipe.version):
                diagnostics.append(issue("RECIPE_NEXT_VERSION_REQUIRED"))
        if not recipes._writable and req.phase == "before_save":
            diagnostics.append(issue("RECIPE_CHECK_UNAVAILABLE"))
        if current and current.authoring != "natural" and (current.selections or any(step.uses for step in current.steps)):
            diagnostics.append(issue("RECIPE_CHECK_UNAVAILABLE"))
        if not recipe.title.strip() or not recipe.description.strip():
            notices.append(issue("RECIPE_DESCRIPTION_REQUIRED"))
        if any(run_id not in (base.origin_runs if base else []) for run_id in recipe.origin_runs):
            diagnostics.append(issue("RECIPE_ORIGIN_REVIEW_REQUIRED"))

    refresh = getattr(provider, "refresh_catalog", None) or provider.discover
    catalog = await refresh(creds)
    by_ref = _visible_refs(catalog)
    for index, proposal in enumerate(req.methods, 1):
        if index not in ready:
            continue
        try:
            semantic_review = review_catalog(catalog, set(proposal.required_semantic_refs))
            if proposal.method.get("catalog_review"):
                approved = MethodWriteRequest.model_validate(proposal.method).catalog_review
                if approved:
                    verify_catalog_review(catalog, approved)
                    if approved != semantic_review:
                        raise RecipeDrift("The reviewed fields changed.")
            if semantic_review:
                ready[index]["catalog_review"] = semantic_review.model_dump(mode="json")
        except RecipeDrift:
            diagnostics.append(issue("METHOD_FIELDS_UNAVAILABLE", method=index))
    scope_review = None
    if recipe:
        numbers = {step.id or f"step_{index}": index for index, step in enumerate(recipe.steps, 1)}
        if req.scope:
            refs = {condition.member for condition in req.scope.filters}
            if req.scope.time_dimension:
                refs.add(req.scope.time_dimension)
            if refs - by_ref.keys() or (req.scope.time_dimension and by_ref[req.scope.time_dimension].kind != "time_dimension"):
                diagnostics.append(issue("SCOPE_FIELDS_UNAVAILABLE"))
            try:
                scope_review = review_catalog(catalog, refs)
            except RecipeDrift:
                if issue("SCOPE_FIELDS_UNAVAILABLE") not in diagnostics:
                    diagnostics.append(issue("SCOPE_FIELDS_UNAVAILABLE"))
            try:
                registry.input_values(recipe.inputs, req.scope.inputs, partial=req.phase == "flow")
            except DecisionLayerError:
                notices.append(issue("RECIPE_INPUT_REQUIRED"))
        if req.phase == "before_save":
            if req.scope is not None and req.scope.confirmed_dates() is None and not (
                    req.scope.period and req.scope.period.mode in {"all", "relative"}
                    and req.scope.period.source != "ai_proposal"):
                notices.append(issue("RECIPE_PERIOD_REQUIRED"))
            if req.scope is None and any(spec.required and spec.default is None for spec in recipe.inputs.values()):
                notices.append(issue("RECIPE_INPUT_REQUIRED"))
        try:
            checked = await compile_recipe(recipe, registry, provider, creds, catalog=catalog)
        except DecisionLayerError:
            diagnostics.append(issue("RECIPE_CHECK_UNAVAILABLE"))
        else:
            problems = [issue(item["code"], step=numbers.get(item["step_id"])) for item in checked["diagnostics"]]
            if checked["status"] == "blocked":
                diagnostics.extend(problems)
            elif checked["status"] == "needs_input":
                notices.extend(problems)
            else:
                compiled = Recipe.model_validate(checked["recipe"])
                if retry and current.compiled_plan.fingerprint != compiled.compiled_plan.fingerprint:
                    diagnostics.append(issue("RECIPE_VERSION_CONFLICT"))

    status = "blocked" if diagnostics else "needs_input" if notices else "valid"
    saved = (recipe is None or retry) and all(state == "published" for index, state, method, sha in definitions.values())
    rendered = render_review(req, status, diagnostics + notices, registry, definitions, base, compiled, by_ref, saved=saved)
    result = {"status": status, "diagnostics": diagnostics + notices, **rendered}
    if status != "valid":
        return result
    signature = digest({
        "methods": [{**ready[index], "name": proposal.name, "required_refs": proposal.required_semantic_refs}
                    for index, proposal in enumerate(req.methods, 1)],
        "recipe": compiled.compiled_plan.fingerprint if compiled else None,
        "base": req.base_version,
        "scope": req.scope.as_dict() if req.scope else None,
        "scope_review": scope_review.model_dump(mode="json") if scope_review else None,
    })
    result.update(review_sha256=signature, publication_order=publication_order,
                  methods=[{"index": index, "status": state, "definition_sha256": sha}
                           for index, state, method, sha in definitions.values()])
    if compiled:
        result.update(plan_fingerprint=compiled.compiled_plan.fingerprint, recipe_version=compiled.version,
                      recipe_status="published" if retry else "ready")
    if req.source:
        if req.expected_review_sha256 != signature:
            raise AssetConflict("The proposal changed. Check the current copy again.")
        if req.source in {"all", "recipe"} and compiled:
            result["recipe_source"] = compiled.model_dump(mode="json")
            if scope_review:
                result["catalog_review"] = scope_review.model_dump(mode="json")
        if req.source == "all":
            result["method_sources"] = [{"name": proposal.name, "method": ready[index],
                                         "required_semantic_refs": proposal.required_semantic_refs}
                                        for index, proposal in enumerate(req.methods, 1)]
        elif req.source in {"method", "guide"}:
            fields = ("content",) if req.source == "method" else ("skill_markdown",)
            result["method_source"] = {key: ready[req.source_index][key] for key in fields if key in ready[req.source_index]}
    return result
