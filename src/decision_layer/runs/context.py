"""Build the scoped query context and persist attempts before provider execution."""

from __future__ import annotations
from ..core.models import Filter, Run, SemanticCatalog
from ..i18n import _
from ..methods.context import ExecutionContext, Scope
from .policy import query_limit, remaining_queries


async def create_context(provider, store, policy, creds, run: Run, *, query_scope=None) -> ExecutionContext:
    if run.query_attempt_baseline is None:
        legacy = len(run.validation_queries) + sum(
            len(s.result.provenance.queries) for s in run.steps
        )
        run.query_attempt_baseline = max(0, legacy - len(run.query_attempts))
    scope = run.plan.scope if query_scope is None else query_scope
    recipe = run.recipe_snapshot
    declared: set[str] = set()
    if recipe:
        declared = {recipe.semantic_scope.primary_metric, *recipe.semantic_scope.related_metrics} - {None, ""}
        for step in recipe.steps:  # measures a step writes are the Recipe's too
            for value in step.bindings.values():
                declared.update(v for v in (value if isinstance(value, list) else [value])
                                if isinstance(v, str) and v.startswith("cube://"))
    # Metrics an instruction names with @ belong to the Recipe (ADR-154, ADR-167).
    from ..recipes.wiring import recipe_mentions
    mentioned = recipe_mentions(recipe)
    # A pipeline that names no field at all reads no data itself (its steps are guides).
    pure_pipeline = recipe is not None and recipe.mode == "pipeline" and not declared and not mentioned
    catalog = (SemanticCatalog(provider="none", instance="none", objects=[]) if pure_pipeline
               else await provider.discover(creds))
    before_query = None
    if recipe and recipe.authoring == "natural":
        from ..recipes.drift import RecipeDrift, check_catalog, check_model, model_manifest

        check_catalog(recipe, catalog)

        def before_query():
            active_model = model_manifest()
            check_model(recipe, active_model)
            if active_model:
                current = active_model["revision"]
                started = run.scope_resolution.setdefault("cube_model_revision", current)
                if started != current:
                    raise RecipeDrift(_("Cube changed during this Run. Start a new Run using one model revision."))

    allowed = None
    if recipe:
        allowed = set(declared)
        allowed.update(o.ref for o in catalog.objects
                       if o.kind == "measure" and ".".join(o.ref.split("://", 1)[1].split("/")[-2:]) in mentioned)
        for ref in list(allowed):
            obj = catalog.get(ref)
            if obj:
                allowed.update(obj.ratio_parts or [])
                if obj.count_measure:
                    allowed.add(obj.count_measure)

    async def persist():
        await store.save(run)

    return ExecutionContext(
        provider=provider,
        credentials=creds,
        catalog=catalog,
        scope=Scope(
            tuple(scope["date_range"]) if scope.get("date_range") else None,
            scope.get("time_dimension"),
            [Filter.model_validate(f) for f in scope.get("filters") or []],
        ),
        max_queries=0 if pure_pipeline else min(remaining_queries(run, policy), policy.max_queries),
        execution_policy=policy,
        run_query_limit=None if pure_pipeline else query_limit(run, policy),
        attempts=run.query_attempts,
        persist_attempts=persist,
        allowed_measures=allowed,
        before_query=before_query,
    )
