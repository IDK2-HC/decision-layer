"""Recipes HTTP routes; analytical work stays in the canonical engine."""
from __future__ import annotations
import yaml
from fastapi import Depends, Query, Request
from fastapi.responses import JSONResponse, Response
from ..i18n import _
from ..core.models import Recipe
from ..recipes.loader import UnknownRecipe, parse_recipe
from ..service import RecipeSearchRequest, RecipeConfigureRequest, RecipePreviewRequest, RecipeRestoreRequest, RecipeSaveRequest, RecipeViewResponse, RecipeYamlRequest
from fastapi import APIRouter
from .dependencies import Caller, Creds, run_origin, waited, require_recipe_permission
from .agent import require_agent_execution

from ..recipes.authoring_check import AuthoringCheck, check_authoring
from ..recipes.authoring import RecipeConflict, RecipeEditError, check_recipe_semantics
from ..recipes.compiler import compile_recipe, natural_recipe, verify_identity
from ..recipes.drift import RecipeDrift, check_catalog, verify_catalog_review
from ..recipes.trial import require_trial
from ..runs.check_evidence import RunResponse, run_response
from ..runs.store import UnknownRun
from ..spaces.models import can_read, require_space

def create_router(settings, provider, recipes, engine):
    registry = engine.registry

    def handoffs_for(recipe: Recipe):
        from ..recipes.handoffs import result_handoffs

        plan = recipe.compiled_plan
        if plan and plan.handoffs is not None:
            return plan.handoffs
        if recipe.authoring != "natural" or plan:
            return result_handoffs(recipe, registry)
        return []

    def view_response(recipe: Recipe) -> RecipeViewResponse:
        return RecipeViewResponse(**recipe.model_dump(), handoffs=handoffs_for(recipe))

    def require_current_authoring(recipe: Recipe) -> None:
        if recipe.authoring != "natural" and (recipe.selections or any(step.uses for step in recipe.steps)):
            raise RecipeEditError(_("This Recipe uses older manual connections. Create a Recipe with step instructions to make changes."))

    router = APIRouter()
    @router.get("/recipes", response_model=list[Recipe])
    async def recipes_list(_caller: Caller) -> list[Recipe]:
        return [r for r in recipes.list() if can_read(_caller, r.space)]

    @router.post("/recipes:search")
    async def recipe_search(req: RecipeSearchRequest, creds: Creds, caller: Caller):
        from ..recipes.routing import search_recipes
        return await search_recipes(recipes, provider, creds, req.question, req.goals, req.inputs, req.limit, visible_recipe=lambda r: can_read(caller, r.space))

    @router.post("/recipes:configure-step", response_model=Recipe)
    async def configure_recipe_step(req: RecipeConfigureRequest, caller: Caller, creds: Creds):
        from ..recipes.configuration import configure_step
        from ..recipes.authoring import RecipeEditError
        try:
            catalog = None
            if 0 <= req.step_index < len(req.recipe.steps):
                manifest = registry.get(req.recipe.steps[req.step_index].method).manifest
                if any(role.default_binding == "unit_count" for role in manifest.roles.values()):
                    catalog = await provider.discover(creds)
            recipe = configure_step(req.recipe, req.step_index, req.reset_parameters, catalog=catalog, registry=registry)
            for spec in recipe.inputs.values():
                spec.label = _(spec.label)
            return recipe
        except (ValueError, KeyError) as exc:
            raise RecipeEditError(str(exc), field="steps") from exc

    @router.post("/recipes:format")
    async def recipe_format(recipe: Recipe, _caller: Caller) -> dict[str, str]:
        recipes.validate(recipe)
        from ..recipes.document import to_document
        return {"yaml": yaml.safe_dump(to_document(recipe, recipes.registry, provider.name, provider.instance), allow_unicode=True, sort_keys=False)}

    @router.post("/recipes:parse", response_model=Recipe)
    async def recipe_parse(req: RecipeYamlRequest, _caller: Caller) -> Recipe:
        from ..recipes.authoring import RecipeEditError

        try:
            document = yaml.safe_load(req.yaml)
            if not isinstance(document, dict):
                raise RecipeEditError(_("Recipe YAML must be a mapping."))
            parsed = parse_recipe(document, provider.name, provider.instance, registry=recipes.registry)
        except yaml.YAMLError as error:
            raise RecipeEditError(_("Recipe YAML syntax is invalid: {error}", error=error)) from error
        except ValueError as error:
            raise RecipeEditError(_("Recipe YAML structure is invalid: {error}", error=error)) from error
        if parsed.authoring != "natural" or parsed.compiled_plan:
            recipes.validate(parsed)
        return parsed

    @router.post("/recipes:validate")
    async def recipe_validate(recipe: Recipe, _caller: Caller, creds: Creds, live: bool = False) -> dict[str, bool]:
        """Validate the shared static contract and, optionally, caller-visible semantic references."""
        recipes.validate(recipe)
        if live:
            await check_recipe_semantics(recipe, provider, creds)
        return {"valid": True, "semantic_checked": live}

    @router.post("/authoring:check")
    async def authoring_check(req: AuthoringCheck, caller: Caller, creds: Creds, request: Request):
        from .permissions import require_method_authoring
        from ..spaces.models import UnknownSpace

        known_spaces = {space.id for space in await request.app.state.spaces.list()}

        def authorize_method(space, *, execute):
            require_method_authoring(settings, caller, space=space, execute=execute)
            if space and space not in known_spaces:
                raise UnknownSpace("Space not found.")

        def authorize_recipe(space, *, publish):
            require_recipe_permission(settings, caller, space=space, publish=publish)
            if space and space not in known_spaces:
                raise UnknownSpace("Space not found.")

        # A request may narrow its own registry; it cannot widen caller access.
        profile = request.headers.get("X-Decision-Layer-Method-Profile")
        methods = frozenset(profile.split(",")) if profile else frozenset()
        return await check_authoring(req, assets=request.app.state.method_assets, recipes=recipes,
                                     provider=provider, creds=creds, authorize_method=authorize_method,
                                     authorize_recipe=authorize_recipe, caller=caller,
                                     method_allowed=lambda name: not methods or name in methods)

    @router.post("/recipes:compile")
    async def recipe_compile(req: RecipeSaveRequest, caller: Caller, creds: Creds):
        require_recipe_permission(settings, caller, space=req.recipe.space)
        return await compile_recipe(req.recipe, registry, provider, creds)

    async def require_compiled(recipe: Recipe, creds: Creds):
        verify_identity(recipe, registry)
        refresh = getattr(provider, "refresh_catalog", None) or provider.discover
        check_catalog(recipe, await refresh(creds))

    def validate_preview(req: RecipePreviewRequest, caller):
        require_space(caller, req.recipe.space)
        if natural_recipe(req.recipe, registry):
            require_recipe_permission(settings, caller, space=req.recipe.space)
        recipes.validate(req.recipe)

    @router.post("/recipes:preview", dependencies=[Depends(require_agent_execution)], response_model=RunResponse, responses={202: {"description": "preview still running"}})
    async def recipe_preview(req: RecipePreviewRequest, creds: Creds, caller: Caller, request: Request, wait: float | None = None):
        """Execute an unsaved pipeline prefix with normal validation, access and query limits."""
        validate_preview(req, caller)
        origin = run_origin(request)
        if req.draft_trial and (req.recipe.status != "draft" or req.recipe.authoring != "natural"
                                or req.recipe.mode != "pipeline" or req.step_index != len(req.recipe.steps) - 1
                                or req.scope.confirmed_dates() is None):
            raise RecipeEditError(_("Test a complete compiled draft with confirmed dates."), field="scope")
        if req.recipe.semantic_scope.catalog_selections:
            await check_recipe_semantics(req.recipe, provider, creds)
        run = await engine.preview(creds, caller, req.recipe, req.step_index, req.scope.as_dict(),
                                   wait=waited(settings, wait), origin=origin, draft_trial=req.draft_trial)
        result = run_response(run)
        return JSONResponse(status_code=202, content=result.model_dump(mode="json")) if run.running else result

    @router.get("/recipes/{name}/edit", response_model=RecipeViewResponse)
    async def recipe_edit(name: str, _caller: Caller) -> RecipeViewResponse:
        recipe = recipes.get(name)
        require_recipe_permission(settings, _caller, publish=True, space=recipe.space)
        require_current_authoring(recipe)
        return view_response(recipe)

    @router.get("/recipes/{name}/history")
    async def recipe_history(name: str, _caller: Caller):
        """Published versions with the reason each one changed, newest first."""
        recipe = recipes.get(name)
        require_space(_caller, recipe.space)
        keys = ("action", "version", "at", "note", "actor_name", "source_run")
        return [{**{key: entry.get(key) for key in keys},
                 **({"trial_run_id": entry["trial_run_id"]} if "trial_run_id" in entry else {})}
                for entry in recipes.history(name)
                if entry.get("action") in ("publish", "archive", "restore")]

    @router.get("/recipes/{name}/reuse")
    async def recipe_reuse(name: str, _caller: Caller):
        from ..recipes.routing import reuse_contract
        recipe = recipes.get(name)
        require_space(_caller, recipe.space)
        return reuse_contract(recipe, registry=registry)

    @router.get("/recipes/{name}/model-status")
    async def recipe_model_status(name: str, caller: Caller, creds: Creds):
        recipe = recipes.get(name)
        require_space(caller, recipe.space)
        if not recipe.compiled_plan:
            return {"status": "unverified", "verification": None}
        verification = "definition" if recipe.compiled_plan.model_members is not None else "metadata_only"
        try:
            await require_compiled(recipe, creds)
        except RecipeDrift as error:
            return {"status": "review", "verification": verification, "message": error.message,
                    "affected_members": error.details.get("members", [])}
        return {"status": "current" if verification == "definition" else "unverified", "verification": verification}

    @router.get("/recipes/{name}", response_model=RecipeViewResponse)
    async def recipe_get(name: str, _caller: Caller, version: str | None = None) -> RecipeViewResponse:
        recipe = recipes.get(name, version)
        require_space(_caller, recipe.space)
        return view_response(recipe)

    @router.put("/recipes/{name}", response_model=RecipeViewResponse)
    async def recipe_save(name: str, req: RecipeSaveRequest, _caller: Caller, creds: Creds, request: Request) -> RecipeViewResponse:
        require_recipe_permission(settings, _caller, publish=True, space=req.recipe.space)
        if req.recipe.space and req.recipe.space not in {s.id for s in await request.app.state.spaces.list()}:
            from ..spaces.models import UnknownSpace
            raise UnknownSpace("Space not found.")
        try:
            existing = recipes.get(name)
        except UnknownRecipe:
            existing = None
        if existing:
            require_recipe_permission(settings, _caller, publish=True, space=existing.space)
            require_current_authoring(existing)
        if req.recipe.name != name:
            raise RecipeEditError("Recipe name must match the URL.")
        if (existing.version if existing else None) != req.base_version:
            raise RecipeConflict(_("Recipe changed. Reload the latest version before saving."))
        if req.trial and existing is not None:
            raise RecipeEditError(_("Draft trial evidence is available only for the first save."), field="trial")
        known_origins = set(existing.origin_runs if existing else [])
        for run_id in dict.fromkeys(req.recipe.origin_runs):
            if run_id in known_origins:
                continue
            source = await engine._owned(run_id, _caller)
            if source.preview or source.status != "completed" or source.running:
                raise RecipeEditError(_("Choose a completed analysis as the Recipe source."), field="origin_runs")
        candidate = req.recipe.model_copy(update={"version": recipes.next_version(name, req.recipe.version), "status": "published"})
        if req.expected_plan_fingerprint or req.trial or natural_recipe(candidate, registry) or existing is not None and existing.authoring == "natural":
            if not candidate.title.strip():
                raise RecipeEditError(_("Write a short title first: people find the procedure by it."), field="title")
            if not candidate.description.strip():
                raise RecipeEditError(_("Write a description first: the AI finds procedures by it."), field="description")
            compiled = await compile_recipe(candidate, registry, provider, creds)
            if compiled["status"] != "valid":
                raise RecipeEditError(_("Review the step instructions before saving this Recipe."),
                                      field="steps", diagnostics=compiled["diagnostics"])
            candidate = Recipe.model_validate(compiled["recipe"])
            if req.expected_plan_fingerprint and req.expected_plan_fingerprint != candidate.compiled_plan.fingerprint:
                raise RecipeConflict(_("The checked procedure changed. Review the current copy again."))
        else:
            recipes.validate(candidate)
        await check_recipe_semantics(candidate, provider, creds)
        if req.trial:
            try:
                trial_run = await engine._owned(req.trial.run_id, _caller)
            except UnknownRun:
                raise RecipeEditError(_("Choose your own draft trial or run the trial again."), field="trial") from None
            require_trial(candidate, trial_run, req.trial.scope)
        if req.expected_plan_fingerprint or req.catalog_review:
            refresh = getattr(provider, "refresh_catalog", None) or provider.discover
            latest = await refresh(creds)
            if req.expected_plan_fingerprint:
                check_catalog(candidate, latest)
            if req.catalog_review:
                verify_catalog_review(latest, req.catalog_review)
        saved = recipes.activate(candidate, req.base_version, actor=_caller.subject, actor_name=_caller.name, note=req.note,
                                 trial_run_id=req.trial.run_id if req.trial else None)
        return view_response(saved)

    @router.delete("/recipes/{name}", status_code=204)
    async def recipe_delete(name: str, _caller: Caller, base_version: str = Query(...)) -> Response:
        require_recipe_permission(settings, _caller, publish=True, space=recipes.get(name, base_version).space)
        recipes.delete(name, base_version, actor=_caller.subject, active_only=True)
        return Response(status_code=204)

    @router.post("/recipes/{name}/restore", response_model=Recipe)
    async def recipe_restore(name: str, req: RecipeRestoreRequest, caller: Caller) -> Recipe:
        historical = recipes.archived(name, req.base_version)
        require_recipe_permission(settings, caller, publish=True, space=historical.space)
        recipes.restore(name, req.base_version, actor=caller.subject)
        return recipes.get(name)

    return router
