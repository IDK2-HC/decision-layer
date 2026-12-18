"""Run engine: executes Recipes and enforces investigation sessions (ADR-021).

- pipeline Recipe: all steps run on start; `$steps.<id>…` feeds earlier results
  into later steps. A step that needs input or is refused stops the pipeline and
  leaves the run open, so the caller can continue with explicit steps.
- investigation Recipe: the MCP client (an LLM) proposes one step at a time; the
  server enforces the Recipe's allowed Methods, its metric scope, the step limit
  and the query budget. The client never gets more power than the Recipe grants.
- ad-hoc Method calls are stored as single-step runs, so every result has a run id.

Runs belong to the caller who started them (ADR-029). Other callers can't see
or continue them; the owner can share one read-only. A shared run is only
shown to a viewer whose own catalog includes every semantic object it used.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from ..core.errors import CapabilityMissing, DecisionLayerError
from ..core.ids import method_ref, new_id, recipe_ref
from ..core.models import (
    AgentSelectionChoice,
    AnalysisGoal,
    AnalysisPlan,
    Artifact,
    ArtifactColumn,
    CallerInfo,
    DatasetSpec,
    DirectCalculationRequest,
    DirectQueryRecord,
    ExecutionAuthor,
    Filter,
    PlanStep,
    Provenance,
    Recipe,
    RecipeInvocation,
    RecipeReview,
    RecipeSelection,
    Result,
    Run,
    RunConclusion,
    RunRetryLink,
    RunningJob,
    ValidationResult,
)
from ..core.periods import ExecutionPolicy, PeriodChoice, resolve_scope
from ..methods import registry as default_registry
from ..methods import InvalidBinding, MethodRegistry
from ..methods.context import ExecutionContext, NeedsInput, QueryBudgetExceeded, Refused
from ..recipes.loader import RecipeStore
from ..semantic.provider import Credentials, SemanticProvider
from ..semantic.providers.cube.compiler import spec_members
from ..validation import builtin as v
from .inventory_gate import (
    INVENTORY_VALIDATOR,
    InventoryGateError,
    inventory_check,
    inventory_decisions,
    inventory_results,
)
from .jobs import JobRunner
from .policy import query_limit, remaining_queries
from .store import RunStore, UnknownRun
from ..i18n import _

from .errors import (
    RunClosed,
    RunLimitExceeded,
    RunBusy,
    MethodNotAllowed,
    PreviewStepInvalid,
    AnalysisContractError,
    ExecutionDeadlineExceeded,
)
from .policy import DEFAULT_MAX_STEPS, DEFAULT_MAX_QUERIES, enforce_step
from .access import _owns, _shared_with, owned_run, visible_run
from .context import create_context
from .steps import _record, execute_step
from ..spaces.models import require_space, can_read


class RunEngine:
    def __init__(
        self,
        provider: SemanticProvider,
        recipes: RecipeStore,
        store: RunStore,
        registry: MethodRegistry = default_registry,
        jobs: JobRunner | None = None,
        policy: ExecutionPolicy | None = None,
    ) -> None:
        self.provider, self.recipes, self.store, self.registry = (
            provider,
            recipes,
            store,
            registry,
        )
        self.jobs = jobs or JobRunner()
        self.policy = policy or ExecutionPolicy()
        self._scope_locks: dict[str, asyncio.Lock] = {}
        self.team_library = None

    def _prepare_scope(self, run: Run, scope: dict[str, Any]) -> None:
        defaults = (
            run.recipe_snapshot.default_scope.model_dump(mode="json")
            if run.recipe_snapshot and run.recipe_snapshot.default_scope
            else None
        )
        # A question without a period falls back to what the Recipe's tools declare (ADR-164):
        # tools that compare whole weeks default to the last closed week, whole months to the last month.
        if not (defaults and (defaults.get("period") or defaults.get("date_range"))):
            preset = self._declared_period(run.recipe_snapshot)
            if preset:
                defaults = {**(defaults or {}), "period": {"mode": "relative", "preset": preset, "timezone": "Asia/Seoul"}}
        try:
            run.plan.scope, run.scope_resolution = resolve_scope(
                scope, defaults, self.policy
            )
            recipe = run.recipe_snapshot
            expressions = _period_expressions(recipe) if recipe and recipe.mode == "pipeline" else []
            if recipe and (expressions or recipe.evaluation_week):
                # The question sets the period; steps compute theirs from it (ADR-157).
                current = run.plan.scope
                date_ref = recipe.default_scope.time_dimension if recipe.default_scope else None
                if current.get("time_dimension") not in (None, date_ref):
                    raise ValueError(_("This procedure uses a separate date field for each dataset. Remove time_dimension from the Run scope."))
                current["time_dimension"] = date_ref
                mode = current["period"]["mode"]
                if mode == "all":
                    raise ValueError(_("Set an analysis period. If the question has no period, follow the procedure's guidance."))
                if mode == "range":
                    from zoneinfo import ZoneInfo
                    from ..recipes import periods as recipe_periods
                    first, last = map(date.fromisoformat, current["date_range"])
                    legacy_unit = recipe.evaluation_week.unit if recipe.evaluation_week and recipe.evaluation_week.history_parameter else None
                    if legacy_unit and not recipe_periods.aligned(first, last, legacy_unit):
                        raise ValueError(_("Use one full calendar month as the evaluation period.") if legacy_unit == "month"
                                         else _("Use a full Monday–Sunday week as the evaluation period."))
                    unit = legacy_unit or ("week" if recipe_periods.aligned(first, last, "week")
                                           else "month" if recipe_periods.aligned(first, last, "month") else None)
                    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
                    inputs = current.setdefault("inputs", {})
                    run.scope_resolution["today"] = today.isoformat()
                    if expressions or not legacy_unit:
                        resolved = {expr: recipe_periods.resolve(expr, first, last, today=today) for expr in expressions}
                        past = [start for expr, (start, end) in resolved.items() if end <= last and expr.strip() != "today"]
                        earliest = min([first, *past])
                        run.scope_resolution["periods"] = {expr: [a.isoformat(), b.isoformat()] for expr, (a, b) in resolved.items()}
                        for name, expr in recipe.periods.items():  # Run snapshots taken before ADR-156
                            inputs[name] = run.scope_resolution["periods"][expr]
                        run.scope_resolution["lookback_weeks"] = (first - earliest).days // 7
                    else:
                        # Legacy weekly Recipes: fixed names filled when declared as hidden inputs.
                        weeks = recipe.evaluation_week.weeks(recipe.steps)
                        earliest = first - timedelta(weeks=weeks)
                        run.scope_resolution["lookback_weeks"] = weeks
                        derived = {
                            "week": (first, last),
                            "previous_week": (first - timedelta(weeks=1), first - timedelta(days=1)),
                            "history": (earliest, first - timedelta(days=1)),
                            "next_week": (last + timedelta(days=1), last + timedelta(weeks=1)),
                            "today": (today, today),
                        }
                        for key, (start, end) in derived.items():
                            if key in recipe.inputs and inputs.get(key) is None:
                                inputs[key] = [start.isoformat(), end.isoformat()]
                        run.scope_resolution["derived_inputs"] = {
                            key: inputs[key] for key in derived if key in recipe.inputs
                        }
                    query_range = [earliest.isoformat(), last.isoformat()]
                    period = PeriodChoice.model_validate({**current["period"], "date_range": query_range})
                    if issue := self.policy.issue(period):
                        raise ValueError(issue)
                    # Key kept for stored Runs; it is the Run's analysis period, whatever its length.
                    run.scope_resolution["evaluation_week"] = [first.isoformat(), last.isoformat()]
                    run.scope_resolution["evaluation_unit"] = unit
                    current["period"] = period.model_dump(mode="json")
                    current["date_range"] = query_range
        except ValueError as exc:
            raise InvalidBinding(str(exc)) from exc
        run.execution_policy = self.policy

    async def _pause(
        self, creds: Credentials, run: Run, pending: dict[str, Any]
    ) -> bool:
        choice = PeriodChoice.model_validate(run.plan.scope["period"])
        issue = self.policy.issue(choice)
        allow_all = self.policy.allow_all
        if run.recipe_snapshot and pending["kind"] in ("pipeline", "preview"):
            last_step = pending.get("step_index", len(run.recipe_snapshot.steps) - 1)
            steps = run.recipe_snapshot.steps[: last_step + 1]
        elif pending.get("step"):
            steps = [PlanStep.model_validate(pending["step"])]
        else:
            steps = []
        if (steps and run.recipe_snapshot and not run.recipe_snapshot.semantic_scope.primary_metric
                and not run.plan.scope.get("filters") and not run.plan.scope.get("time_dimension")
                and all(not self.registry.get(step.method, step.method_version).manifest.roles
                        and not self.registry.get(step.method, step.method_version).manifest.requires_period for step in steps)):
            return False
        for step in steps:
            manifest = self.registry.get(step.method, step.method_version).manifest
            fixed = (
                run.recipe_snapshot.method_parameters.get(step.method)
                if run.recipe_snapshot
                else None
            )
            params = {**step.params, **(fixed.fixed if fixed else {})}
            if manifest.requires_period or any(
                spec.meaning == "period"
                and spec.type == "boolean"
                and params.get(name, spec.default) is True
                for name, spec in manifest.parameters.items()
            ):
                allow_all = False
                if choice.mode == "all":
                    issue = _(
                        "This analysis needs a date range. Choose its start and end dates."
                    )
        field, candidates = "period", []
        pipeline = bool(run.recipe_snapshot and run.recipe_snapshot.mode == "pipeline")
        if not issue and choice.mode == "range" and not (pipeline and not run.plan.scope.get("time_dimension")):
            first = steps[0] if steps else None
            metric = first.bindings.get("metric") if first else None
            if metric == "$scope.primary_metric" or not metric:
                metric = (
                    run.recipe_snapshot.semantic_scope.primary_metric
                    if run.recipe_snapshot
                    else None
                )
            if isinstance(metric, str) and not metric.startswith("$"):
                ctx = await self._context(creds, run)
                try:
                    dimension = ctx.time_dimension_for(metric)
                    run.plan.scope["time_dimension"] = dimension
                except NeedsInput as exc:
                    issue, field, candidates = (
                        exc.question,
                        "time_dimension",
                        exc.details["candidates"],
                    )
                except Refused as exc:
                    issue, field = exc.message, "time_dimension"
        if not issue:
            run.needs_input = None
            run.pending_execution = None
            return False
        if field == "time_dimension":
            reason = "TIME_DIMENSION_REQUIRED"
        elif choice.mode == "unresolved":
            reason = "PERIOD_UNRESOLVED"
        elif choice.mode == "all":
            reason = (
                "RANGE_REQUIRED" if self.policy.allow_all else "ALL_PERIODS_DISABLED"
            )
        else:
            reason = "PERIOD_TOO_LONG"
        run.needs_input = {
            "field": field,
            "reason_code": reason,
            "question": _(issue),
            "candidates": candidates,
            "policy_revision": self.policy.revision,
            "allow_all": allow_all,
            "max_period_days": self.policy.max_period_days,
        }
        if run.pending_execution is not None and run.pending_execution != pending:
            run.scope_revision += 1
        run.pending_execution = pending
        run.running = None
        return True

    async def set_scope(
        self,
        creds: Credentials,
        caller: CallerInfo,
        run_id: str,
        scope: dict[str, Any],
        base_revision: int,
        wait: float | None = None,
    ) -> Run:
        async with self._scope_locks.setdefault(run_id, asyncio.Lock()):
            run = await self._owned(run_id, caller)
            if (
                run.running
                or run.steps
                or run.validation_queries
                or run.query_attempts
                or run.status != "open"
            ):
                raise RunBusy(
                    _(
                        "Start a new Run to change the period after execution has started."
                    )
                )
            if run.scope_revision != base_revision:
                raise RunBusy(
                    _(
                        "The analysis conditions have changed. Reload the Run before continuing."
                    )
                )
            if not run.pending_execution:
                raise InvalidBinding(_("This Run has no pending period request."))
            pending = run.pending_execution
            # Filters, inputs and provider context cannot be replaced by a period update.
            if set(scope) - {"period", "date_range", "time_dimension"}:
                raise InvalidBinding(_("Only period and time dimension may change here."))
            merged = {
                k: v
                for k, v in run.plan.scope.items()
                if k not in ("period", "date_range")
            }
            self._prepare_scope(run, {**merged, **scope})
            run.scope_revision += 1
            if await self._pause(creds, run, pending):
                await self.store.save(run)
                return run
            run.pending_execution = None
            run.error = None
            kind = pending["kind"]
            if kind == "investigation":
                await self.store.save(run)
                return run
            run.running = RunningJob(
                kind=kind, method=pending.get("step", {}).get("method")
            )
            await self.store.save(run)

            async def resume(current: Run):
                if kind == "pipeline":
                    current.validation = await self._recipe_validators(creds, current)
                    await self._pipeline(creds, current)
                elif kind == "preview":
                    await self._preview_steps(creds, current, pending["step_index"])
                else:
                    await self._execute(
                        creds,
                        current,
                        PlanStep.model_validate(pending["step"]),
                        author=ExecutionAuthor.model_validate(pending["author"])
                        if pending.get("author")
                        else None,
                    )
                    if kind == "adhoc":
                        current.status, current.finished_at = "completed", _now()
                        current.ensure_conclusion()

            await self._run_job(run_id, resume, wait)
            return await self.store.get(run_id)

    # ── lifecycle ─────────────────────────────────────────────────────────
    # Execution entry points take `wait`: seconds to wait for the background job (None = until done).
    # They return the run as stored; `run.running` is still set when the job outlived the wait.
    async def start(
        self,
        creds: Credentials,
        caller: CallerInfo,
        *,
        recipe: str | None,
        question: str | None,
        scope: dict[str, Any],
        wait: float | None = None,
        origin: Literal["python", "api", "web", "mcp"] = "python",
        author: ExecutionAuthor | None = None,
        goals: list[AnalysisGoal] | None = None,
        recipe_selection: RecipeSelection | None = None,
        interactive: bool = False,
        recipe_review: list[RecipeReview] | None = None,
        retry_of: RunRetryLink | None = None,
        guide: str | None = None,
        space: str | None = None,
        title: str | None = None,
    ) -> Run:
        if origin == "mcp" and not (question and question.strip()):
            raise AnalysisContractError(
                _("Start the analysis with the original user question."),
                next_tool="start_analysis",
            )
        guidance = []
        if guide:
            from ..methods.skills import SkillMethod

            selected = self.registry.get(guide)
            if not isinstance(selected, SkillMethod):
                raise InvalidBinding(_("guide must name a registered Skill Method"))
            guidance = [selected.guide.model_copy(deep=True)]
        rec = self.recipes.get(recipe) if recipe else None
        require_space(caller, rec.space if rec else None)
        if rec:
            await self._check_compiled_recipe(rec, creds)
            from ..recipes.compiler import verify_invocation_filters

            verify_invocation_filters(rec, self.registry, scope.get("filters") or [])
        guidance.extend(self._recipe_guides(rec, caller))
        guide_space = self.registry.get(guide).manifest.space if guide else None
        scopes = {value for value in (space, rec.space if rec else None, guide_space) if value}
        if len(scopes) > 1:
            raise InvalidBinding(_("Use one space per analysis."))
        space = next(iter(scopes), None)
        require_space(caller, space)
        team_context = await self.team_library.context(caller, space) if space and self.team_library else {}
        notes = team_context.get('notes', [])
        goals = goals or []
        if origin == "mcp" and not goals:
            raise AnalysisContractError(
                _("Record the requested answers as goals before execution."),
                next_tool="start_analysis",
            )
        if len({goal.id for goal in goals}) != len(goals):
            raise InvalidBinding(_("Goal IDs must be unique."))
        if goals:
            await self.provider.resolve(
                sorted({ref for goal in goals for ref in goal.semantic_refs}), creds
            )
        if recipe_selection and not rec:
            raise InvalidBinding(_("A Recipe selection requires a Recipe."))
        if rec and origin == "mcp" and not recipe_selection:
            raise AnalysisContractError(
                _("Record why this Recipe fits and which goals it covers."),
                next_tool="start_analysis",
            )
        if rec:
            from ..recipes.routing import compatibility, semantic_refs

            if refs := sorted(semantic_refs(rec.model_dump(mode="json"))):
                await self.provider.resolve(refs, creds)
            selected_ids = (
                recipe_selection.goal_ids
                if recipe_selection
                else [goal.id for goal in goals]
            )
            if goals and not selected_ids:
                raise InvalidBinding(_("Select at least one goal for this Recipe."))
            if set(selected_ids) - {goal.id for goal in goals}:
                raise InvalidBinding(_("Recipe selection references an unknown goal."))
            if (gate := inventory_check(rec)) and set(selected_ids) != set(gate.targets):
                raise InvalidBinding(
                    _("Select the goals defined by the Recipe's required inventory check."),
                    required_goal_ids=list(gate.targets),
                )
            check = compatibility(
                rec,
                [goal for goal in goals if goal.id in selected_ids],
                scope.get("inputs") or {},
                registry=self.registry,
            )
            if check["conflicts"]:
                raise InvalidBinding(
                    _("This Recipe cannot cover the selected goals."),
                    conflicts=check["conflicts"],
                )
        if rec:
            scope = {
                **scope,
                "inputs": self.registry.input_values(
                    rec.inputs, scope.get("inputs") or {}
                ),
            }
        reviews, candidates = list(recipe_review or []), []
        if origin == "mcp" or reviews:
            from ..recipes.routing import search_recipes, reuse_contract

            candidates = (
                await search_recipes(
                    self.recipes,
                    self.provider,
                    creds,
                    question or "",
                    goals,
                    scope.get("inputs") or {},
                    5,
                    visible_recipe=lambda r: can_read(caller, r.space),
                )
            )["candidates"]
            by_ref = {item.recipe: item for item in reviews}
            if len(by_ref) != len(reviews):
                raise InvalidBinding(_("Review each Recipe version only once."))
            selected_ref = recipe_ref(rec.name, rec.version) if rec else None
            visible_refs = {item["recipe"] for item in candidates} | (
                {selected_ref} if selected_ref else set()
            )
            if set(by_ref) - visible_refs:
                raise InvalidBinding(
                    _("Recipe reviews must reference current visible candidates.")
                )
            if any(
                item.decision == "selected" and item.recipe != selected_ref
                for item in reviews
            ):
                raise InvalidBinding(
                    _("The selected review must match the executed Recipe.")
                )
            if rec and recipe_selection:
                if (
                    selected_ref in by_ref
                    and by_ref[selected_ref].decision != "selected"
                ):
                    raise InvalidBinding(
                        _("An executed Recipe cannot be recorded as skipped.")
                    )
                reviews = [item for item in reviews if item.recipe != selected_ref]
                reviews.append(
                    RecipeReview(
                        recipe=selected_ref,
                        decision="selected",
                        reason=recipe_selection.reason,
                    )
                )
                if selected_ref not in {item["recipe"] for item in candidates}:
                    candidates = candidates + [
                        {
                            "recipe": selected_ref,
                            "name": rec.name,
                            "objective": rec.routing.objective,
                            "reuse": reuse_contract(rec, registry=self.registry),
                        }
                    ]
            if not rec:
                missing = [item for item in candidates if item["recipe"] not in by_ref]
                if missing:
                    raise AnalysisContractError(
                        _("Review the available Recipe candidates before starting a new procedure. Record a concrete skip reason; a historical date in source_question is not a fixed execution period."),
                        next_tool="find_recipes",
                        candidates=missing,
                    )
        filters = [
            *(rec.semantic_scope.required_filters if rec else []),
            *(Filter.model_validate(f) for f in scope.get("filters") or []),
        ]
        run = Run(
            space=space,
            title=title,
            team_notes=notes,
            team_notes_omitted=team_context.get('omitted_notes', 0),
            id=new_id("run"),
            caller=caller,
            origin=origin,
            author=author,
            retry_of=retry_of,
            plan=AnalysisPlan(
                question=question,
                recipe=recipe_ref(rec.name, rec.version) if rec else None,
                scope={
                    **scope,
                    "filters": [f.model_dump(mode="json") for f in filters],
                },
                resolved=_resolved(rec),
            ),
            recipe_snapshot=rec,
            method_guides=guidance,
            goals=goals,
            recipe_selection=recipe_selection,
            interactive=interactive,
            recipe_review=reviews,
            recipe_candidates=candidates,
            recipe_invocation=RecipeInvocation(
                recipe=recipe_ref(rec.name, rec.version), goal_ids=selected_ids
            )
            if rec
            else None,
        )
        self._prepare_scope(run, run.plan.scope)
        if await self._pause(
            creds,
            run,
            {"kind": "pipeline" if rec and rec.mode == "pipeline" else "investigation"},
        ):
            await self.store.save(run)
            return run
        if rec and rec.mode != "pipeline":
            run.validation = await self._recipe_validators(creds, run)
        if not (rec and rec.mode == "pipeline"):
            await self.store.save(run)
            return run
        run.running = RunningJob(kind="pipeline")
        await self.store.save(run)

        async def pipeline(current):
            current.validation = await self._recipe_validators(creds, current)
            await self._pipeline(creds, current)

        await self._run_job(run.id, pipeline, wait)
        return await self.store.get(run.id)

    def _recipe_guides(self, recipe, caller):
        if not recipe:
            return []
        snapshots = []
        refs = list(recipe.guides)
        if recipe.answer and all(ref.name != recipe.answer.method for ref in refs):
            from ..core.models import GuideReference
            answer = self.registry.get(recipe.answer.method, recipe.answer.version)
            refs.append(GuideReference(name=answer.manifest.name, version=answer.manifest.version))
        for ref in refs:
            method = self.registry.get(ref.name, ref.version)
            group = method.manifest.space or getattr(method, "definition_group", None)
            if method.manifest.implementation != "skill" or (group and group != recipe.space):
                raise InvalidBinding(_("Choose a Skill available to this Recipe's team."))
            require_space(caller, group)
            snapshots.append(method.guide.model_copy(deep=True))
        return snapshots

    async def use_recipe(
        self,
        creds: Credentials,
        caller: CallerInfo,
        run_id: str,
        recipe: str,
        selection: RecipeSelection,
        inputs: dict[str, Any],
        wait: float | None = None,
    ) -> Run:
        """Attach one pipeline to an open exploration without changing earlier query scope."""
        async with self._scope_locks.setdefault(run_id, asyncio.Lock()):
            run = await self._owned(run_id, caller)
            if run.status != "open" or run.running or run.recipe_snapshot:
                raise RunBusy(_("This Run cannot start another Recipe."))
            rec = self.recipes.get(recipe)
            require_space(caller, rec.space)
            await self._check_compiled_recipe(rec, creds)
            from ..recipes.compiler import verify_invocation_filters

            verify_invocation_filters(rec, self.registry, run.plan.scope.get("filters") or [])
            if run.space and rec.space and run.space != rec.space:
                raise InvalidBinding(_("Use a Recipe from this analysis space."))
            if rec.space and not run.space:
                run.space = rec.space
                context = await self.team_library.context(caller, rec.space) if self.team_library else {}
                run.team_notes = context.get('notes', [])
                run.team_notes_omitted = context.get('omitted_notes', 0)
            if rec.mode != "pipeline":
                raise InvalidBinding(
                    _("Only a pipeline Recipe can be attached to an existing exploration.")
                )
            if inventory_check(rec):
                raise InvalidBinding(_("Start a new Run for a Recipe with a required inventory check."))
            from ..recipes.routing import compatibility, semantic_refs

            if refs := sorted(semantic_refs(rec.model_dump(mode="json"))):
                await self.provider.resolve(refs, creds)
            if not selection.goal_ids or set(selection.goal_ids) - {
                goal.id for goal in run.goals
            }:
                raise InvalidBinding(_("Select recorded goals for the Recipe."))
            check = compatibility(
                rec,
                [goal for goal in run.goals if goal.id in selection.goal_ids],
                inputs,
                registry=self.registry,
            )
            if check["conflicts"]:
                raise InvalidBinding(
                    _("This Recipe cannot cover the selected goals."),
                    conflicts=check["conflicts"],
                )
            values = self.registry.input_values(rec.inputs, inputs)
            previous_filters = [
                Filter.model_validate(item)
                for item in run.plan.scope.get("filters", [])
            ]
            if run.query_attempts and any(
                item not in previous_filters
                for item in rec.semantic_scope.required_filters
            ):
                raise InvalidBinding(
                    _("This Recipe requires different shared filters. Start a new Run.")
                )
            run.method_guides.extend(self._recipe_guides(rec, caller))
            if rec.evaluation_week and (run.steps or run.query_attempts or run.validation_queries):
                raise InvalidBinding(_("Start a new Run to use the evaluation week's comparison window."))
            run.recipe_snapshot = rec.model_copy(deep=True)
            if rec.evaluation_week:
                self._prepare_scope(run, run.plan.scope)
            run.recipe_selection = selection
            run.plan.recipe = recipe_ref(rec.name, rec.version)
            run.recipe_review.append(
                RecipeReview(
                    recipe=run.plan.recipe, decision="selected", reason=selection.reason
                )
            )
            if run.plan.recipe not in {
                item.get("recipe") for item in run.recipe_candidates
            }:
                from ..recipes.routing import reuse_contract

                run.recipe_candidates.append(
                    {
                        "recipe": run.plan.recipe,
                        "name": rec.name,
                        "objective": rec.routing.objective,
                        "reuse": reuse_contract(rec, registry=self.registry),
                    }
                )
            run.plan.resolved.update(_resolved(rec))
            run.plan.scope["inputs"] = values
            run.plan.scope["filters"] = [
                item.model_dump(mode="json")
                for item in previous_filters
                + [
                    item
                    for item in rec.semantic_scope.required_filters
                    if item not in previous_filters
                ]
            ]
            run.recipe_invocation = RecipeInvocation(
                recipe=run.plan.recipe,
                goal_ids=selection.goal_ids,
                step_id_map={
                    step.id
                    or f"step_{index + 1}": f"recipe_1_{step.id or f'step_{index + 1}'}"
                    for index, step in enumerate(rec.steps)
                },
            )
            run.interactive = True
            if await self._pause(creds, run, {"kind": "pipeline"}):
                await self.store.save(run)
                return run
            run.running, run.error = RunningJob(kind="pipeline"), None
            await self.store.save(run)

            async def pipeline(current):
                current.validation.extend(await self._recipe_validators(creds, current))
                await self._pipeline(creds, current)

            await self._run_job(run.id, pipeline, wait)
            return await self.store.get(run.id)

    async def preview(
        self,
        creds: Credentials,
        caller: CallerInfo,
        recipe: Recipe,
        step_index: int,
        scope: dict[str, Any],
        wait: float | None = None,
        origin: Literal["python", "api", "web", "mcp"] = "python",
        *,
        draft_trial: bool = False,
    ) -> Run:
        require_space(caller, recipe.space)
        await self._check_compiled_recipe(recipe, creds)
        from ..recipes.compiler import verify_invocation_filters

        verify_invocation_filters(recipe, self.registry, scope.get("filters") or [])
        if (
            recipe.mode != "pipeline"
            or step_index < 0
            or step_index >= len(recipe.steps)
        ):
            raise PreviewStepInvalid(
                _("Choose an existing pipeline step to preview"), step_index=step_index
            )
        scope = {
            **scope,
            "inputs": self.registry.input_values(
                recipe.inputs, scope.get("inputs") or {}
            ),
        }
        filters = [
            *recipe.semantic_scope.required_filters,
            *(Filter.model_validate(value) for value in scope.get("filters") or []),
        ]
        context = await self.team_library.context(caller, recipe.space) if recipe.space and self.team_library else {}
        run = Run(
            space=recipe.space,
            team_notes=context.get('notes', []),
            team_notes_omitted=context.get('omitted_notes', 0),
            id=new_id("run"),
            caller=caller,
            origin=origin,
            preview=True,
            draft_trial=draft_trial,
            method_guides=self._recipe_guides(recipe, caller),
            recipe_snapshot=recipe,
            plan=AnalysisPlan(
                scope={
                    **scope,
                    "filters": [f.model_dump(mode="json") for f in filters],
                },
                resolved=_resolved(recipe),
            ),
            running=RunningJob(kind="preview", method=recipe.steps[step_index].method),
        )
        self._prepare_scope(run, run.plan.scope)
        if draft_trial:
            if issue := self.policy.issue(PeriodChoice.model_validate(run.plan.scope["period"])):
                raise InvalidBinding(issue)
            scope_refs = {item["member"] for item in run.plan.scope.get("filters", [])}
            if date_ref := run.plan.scope.get("time_dimension"):
                scope_refs.add(date_ref)
            if scope_refs:
                visible = {item.ref: item for item in await self.provider.resolve(sorted(scope_refs), creds) if item.public}
                if scope_refs - visible.keys():
                    raise InvalidBinding(_("Choose available Cube fields for the trial scope."))
                if date_ref and visible[date_ref].kind != "time_dimension":
                    raise InvalidBinding(_("'{ref}' is not a time dimension", ref=date_ref))
        paused = await self._pause(creds, run, {"kind": "preview", "step_index": step_index})
        if draft_trial and paused:
            raise InvalidBinding(run.needs_input["question"], **run.needs_input)

        await self.store.save(run)
        if paused:
            return run
        try:
            await self._run_job(run.id, lambda current: self._preview_steps(creds, current, step_index), wait)
        except Exception:
            if not draft_trial:
                raise
            failed = await self.store.get(run.id)
            if not failed.error:
                raise
            return failed
        return await self.store.get(run.id)

    async def step(
        self,
        creds: Credentials,
        caller: CallerInfo,
        run_id: str,
        step: PlanStep,
        wait: float | None = None,
        author: ExecutionAuthor | None = None,
        input_maps: dict | None = None,
        selection_choices: dict[str, AgentSelectionChoice] | None = None,
    ) -> tuple[Run, Result | None]:
        async with self._scope_locks.setdefault(run_id, asyncio.Lock()):
            return await self._step(
                creds, caller, run_id, step, wait, author, input_maps, selection_choices
            )

    async def _step(self, creds, caller, run_id, step, wait, author, input_maps=None, selection_choices=None):
        run = await self._owned(run_id, caller)
        gate = inventory_check(run.recipe_snapshot)
        if gate:
            # Only the saved plan can advance this pipeline. A caller cannot relabel
            # a refused target or submit a fresh ID with literal input filters.
            decisions = inventory_decisions(run)
            raise InventoryGateError(
                _("This Recipe executes its pinned steps. Review the recorded inventory checks."),
                run_id=run.id,
                goal_ids=list(gate.targets),
                unverified_or_missing=[
                    value.model_dump(mode="json") for value in decisions.values() if value.status != "pass"
                ],
            )
        if run.active_skill_step:
            raise RunBusy(
                _("Finish the active Skill step before starting another step."),
                step_id=run.active_skill_step,
            )
        if input_maps:
            if not run.awaiting_wiring:
                self._enforce(run, step, check_budget=False, check_step_limit=False)
            from ..methods.invocation import invocation_inputs

            step = step.model_copy(
                update={
                    "bindings": invocation_inputs(
                        self.registry.get(step.method, step.method_version).manifest,
                        bindings=step.bindings,
                        **input_maps,
                    )
                }
            )
        if run.awaiting_wiring:
            if step.id == run.awaiting_wiring["step_id"]:
                return await self._wire(creds, run, step, wait, author, selection_choices or {})
            raise RunBusy(
                _("Connect Recipe step {step} first. Its inputs are in awaiting_wiring.", step=run.awaiting_wiring["step_id"]),
                step_id=run.awaiting_wiring["step_id"],
            )
        if selection_choices:
            raise InvalidBinding(_("This Run is not waiting for a shared selection."))
        if step.id:
            for record in run.steps:
                if record.step.id == step.id:
                    if (
                        record.requested_step or record.step
                    ).model_dump() == step.model_dump():
                        return run, record.result
                    raise InvalidBinding(
                        _("This step ID already has a different request."), step_id=step.id
                    )
            if run.active_step and run.active_step.id == step.id:
                if run.active_step.model_dump() == step.model_dump():
                    return run, None
                raise InvalidBinding(
                    _("This step ID is executing a different request."), step_id=step.id
                )
        if run.status != "open":
            raise RunClosed(
                _("The run is already {status}", status=run.status), run_id=run_id
            )
        if run.running:
            raise RunBusy(
                _(
                    "The previous step is still running. Request the next step when it has finished"
                ),
                run_id=run_id,
            )
        if run.origin == "mcp" and not (step.purpose and step.purpose.strip()):
            raise AnalysisContractError(
                _(
                    "Each analysis step needs a purpose explaining how it answers the question."
                ),
                run_id=run_id,
                next_tool="run_step",
            )
        if set(step.goal_ids) - {goal.id for goal in run.goals}:
            raise InvalidBinding(_("The step references an unknown goal."))
        if run.origin == "mcp" and run.goals and not step.goal_ids:
            raise AnalysisContractError(
                _("Link this step to at least one requested goal."), next_tool="run_step"
            )
        if step.exploration and run.recipe_snapshot:
            if (
                not self.policy.allow_recipe_extension
                or not run.recipe_invocation
                or not run.recipe_invocation.completed
            ):
                raise MethodNotAllowed(
                    _("Finish the Recipe successfully before adding exploration steps.")
                )
        step = step.model_copy(update={"id": step.id or f"step_{len(run.steps) + 1}"})
        if any(record.step.id == step.id for record in run.steps):
            raise InvalidBinding(
                _("This step ID is already recorded. Inspect the existing result before continuing."),
                run_id=run_id,
                step_id=step.id,
            )
        self._enforce(run, step)
        self.registry.plannable(step.method, step.method_version)
        if "period" not in run.plan.scope:
            self._prepare_scope(run, run.plan.scope)
        if await self._pause(
            creds,
            run,
            {
                "kind": "step",
                "step": step.model_dump(mode="json"),
                "author": author.model_dump(mode="json") if author else None,
            },
        ):
            await self.store.save(run)
            return run, Result(
                status="needs_input",
                run_id=run.id,
                needs_input={
                    **run.needs_input,
                    "scope_revision": run.scope_revision,
                    "next_tool": "set_run_scope",
                },
            )
        run.running, run.error = RunningJob(kind="step", method=step.method), None
        run.active_step = step.model_copy(deep=True)
        await self.store.save(run)
        _done, result = await self._run_job(
            run_id, lambda r: self._execute(creds, r, step, author=author), wait
        )
        return await self.store.get(run_id), result

    async def skill_query(
        self, creds, caller, run_id, step_id, req, author=None, wait=None
    ):
        from .skills import active, query

        async with self._scope_locks.setdefault(run_id, asyncio.Lock()):
            run = await self._owned(run_id, caller)
            active(run, step_id)
            if run.running:
                raise RunBusy(_("A query is already running."))
            run.running, run.error = (
                RunningJob(kind="step", method=run.steps[-1].step.method),
                None,
            )
            await self.store.save(run)
            _done, value = await self._run_job(
                run.id,
                lambda current: query(self, creds, current, step_id, req, author),
                wait,
            )
            return await self.store.get(run.id), value

    async def finish_skill(
        self, creds, caller, run_id, step_id, req, author=None, wait=None
    ):
        from .skills import finish

        async with self._scope_locks.setdefault(run_id, asyncio.Lock()):
            run = await self._owned(run_id, caller)
            if run.running:
                raise RunBusy(_("Wait for the active query to finish."))
            finish(self, run, step_id, req, author)
            if run.draft_trial and req.status == "refused":
                run.status, run.finished_at = "failed", _now()
                run.ensure_conclusion()
            await self.store.save(run)
            if (
                req.status == "completed"
                and run.recipe_snapshot
                and run.recipe_snapshot.mode == "pipeline"
            ):
                run.running = RunningJob(kind="pipeline")
                await self.store.save(run)
                await self._run_job(
                    run.id, lambda current: self._pipeline(creds, current), wait
                )
            return await self.store.get(run.id)

    async def complete(
        self,
        caller: CallerInfo,
        run_id: str,
        summary: str | None = None,
        conclusion: RunConclusion | None = None,
        author: ExecutionAuthor | None = None,
        calculations: list[DirectCalculationRequest] | None = None,
    ) -> Run:
        async with self._scope_locks.setdefault(run_id, asyncio.Lock()):
            return await self._complete(caller, run_id, summary, conclusion, author, calculations)

    async def _complete(self, caller, run_id, summary, conclusion, author, calculations):
        run = await self._owned(run_id, caller)
        if run.direct_queries:
            return await self._complete_direct(run, conclusion, author, calculations or [])
        if calculations:
            raise InvalidBinding(_("Direct calculations require a direct Cube Run."))
        if run.active_skill_step:
            raise RunBusy(
                _("Finish or refuse the active Skill step before completing the Run.")
            )
        attaching = (
            run.status == "completed"
            and not run.summary
            and run.conclusion is not None
            and run.conclusion.source == "execution"
            and conclusion is not None
        )
        if run.status != "open" and not attaching:
            raise RunClosed(
                _("The run is already {status}", status=run.status), run_id=run_id
            )
        if run.running:
            raise RunBusy(
                _("Wait for the running step before completing the analysis"),
                run_id=run_id,
            )
        unavailable_without_query = bool(
            run.goals
            and conclusion
            and conclusion.goal_outcomes
            and not run.steps
            and not run.query_attempts
            and all(
                outcome.status in ("unsupported", "blocked")
                for outcome in conclusion.goal_outcomes
            )
        )
        if run.needs_input and not unavailable_without_query:
            raise InvalidBinding(
                _("Resolve the pending analysis period before completing the Run.")
            )
        unsupported_only = bool(
            run.goals and conclusion and conclusion.goal_outcomes and not run.steps
        )
        if run.origin == "mcp" and (
            not run.steps
            and not unsupported_only
            or conclusion is None
            or not conclusion.answer.strip()
            or run.steps
            and not conclusion.findings
            or any(
                not finding.text.strip() or not (finding.step_indices or finding.trial_ids)
                for finding in conclusion.findings
            )
        ):
            raise AnalysisContractError(
                _(
                    "Complete the analysis with an answer and findings linked to recorded steps."
                ),
                run_id=run_id,
                next_tool="complete_run",
            )
        if conclusion and any(
            i < 0 or i >= len(run.steps)
            for finding in conclusion.findings
            for i in finding.step_indices
        ):
            raise InvalidBinding(
                _("Conclusion evidence must reference recorded step indices")
            )
        if run.goals:
            from .goals import validate_outcomes

            validate_outcomes(run, conclusion)
        if unavailable_without_query:
            run.needs_input, run.pending_execution = None, None
        run.awaiting_wiring = None  # a Run reported as stopped keeps its record, not its wait
        run.conclusion = (
            conclusion.model_copy(update={"source": "caller"}) if conclusion else None
        )
        run.conclusion_author = author
        if conclusion and summary is None:
            summary = conclusion.answer
        run.status, run.summary = "completed", summary
        if not attaching:
            run.finished_at = _now()
        run.ensure_conclusion()
        await self.store.save(run)
        return run

    async def _complete_direct(self, run, conclusion, author, calculations) -> Run:
        from .direct_calculations import calculate

        self._require_direct_continuation(run)
        if run.status != "completed":
            raise InvalidBinding(_("Record a successful query before completing the direct Cube Run."))
        if not conclusion or not conclusion.answer.strip() or conclusion.findings or conclusion.goal_outcomes:
            raise InvalidBinding(_("Give a short answer for the recorded queries without Method step references."))
        run.direct_calculations = [calculate(run, request) for request in calculations]
        run.conclusion = conclusion.model_copy(update={"source": "caller"})
        run.conclusion_author = author
        run.summary = conclusion.answer
        run.finished_at = _now()
        await self.store.save(run)
        return run

    def _require_direct_continuation(self, run: Run) -> None:
        if not run.direct_queries:
            raise InvalidBinding(_("The Run does not contain a direct Cube query."))
        if run.running:
            raise RunBusy(_("Wait for the active query to finish."), run_id=run.id)
        if run.conclusion and run.conclusion.source == "caller":
            raise RunClosed(_("The direct Cube Run already has a final conclusion."), run_id=run.id)

    async def adhoc(
        self,
        creds: Credentials,
        caller: CallerInfo,
        step: PlanStep,
        scope: dict[str, Any],
        wait: float | None = None,
        origin: Literal["python", "api", "web", "mcp"] = "python",
        question: str | None = None,
        author: ExecutionAuthor | None = None,
        preview: bool = False,
        title: str | None = None,
    ) -> tuple[Run, Result | None]:
        if origin == "mcp":
            raise AnalysisContractError(
                _(
                    "MCP analysis methods must execute inside an existing Run. Start with start_analysis, then use run_step."
                ),
                next_tool="start_analysis",
            )
        method = self.registry.plannable(
            step.method, step.method_version
        )  # unknown names fail before anything is stored
        require_space(caller, method.manifest.space)
        run = Run(
            id=new_id("run"),
            title=title,
            space=method.manifest.space,
            caller=caller,
            origin=origin,
            author=author,
            preview=preview,
            plan=AnalysisPlan(question=question, scope=scope),
            running=RunningJob(kind="adhoc", method=step.method),
        )
        self._prepare_scope(run, scope)
        if await self._pause(
            creds,
            run,
            {
                "kind": "adhoc",
                "step": step.model_dump(mode="json"),
                "author": author.model_dump(mode="json") if author else None,
            },
        ):
            await self.store.save(run)
            return run, Result(
                status="needs_input",
                run_id=run.id,
                needs_input={**run.needs_input, "scope_revision": run.scope_revision},
            )
        await self.store.save(run)

        async def body(r: Run) -> Result:
            result = await self._execute(creds, r, step, author=author)
            if not r.active_skill_step:
                r.status, r.finished_at = "completed", _now()
                r.ensure_conclusion()
            return result

        _done, result = await self._run_job(run.id, body, wait)
        return await self.store.get(run.id), result

    async def query_cube(
        self, creds: Credentials, caller: CallerInfo, spec: DatasetSpec, *,
        question: str | None = None, title: str | None = None, space: str | None = None,
        run_id: str | None = None,
        author: ExecutionAuthor | None = None, wait: float | None = None,
    ) -> Run:
        if self.provider.name != "cube":
            raise CapabilityMissing(_("Direct query requires a Cube connection."))
        if spec.grain != "aggregate" or spec.entity or not spec.measures or not spec.time or not spec.time.date_range:
            raise InvalidBinding(_("Direct Cube queries require aggregate measures and an explicit date range."))
        row_limit = min(1000, self.policy.max_result_rows)
        if spec.limit_rows is None or not 1 <= spec.limit_rows <= row_limit:
            raise InvalidBinding(_("Set a row limit between 1 and {limit}.", limit=row_limit))
        period = PeriodChoice(mode="range", date_range=spec.time.date_range)
        if issue := self.policy.issue(period):
            raise InvalidBinding(issue)

        scope = {
            "date_range": list(spec.time.date_range),
            "time_dimension": spec.time.dimension,
            "filters": [item.model_dump(mode="json") for item in spec.filters],
        }
        if run_id is None:
            if not question or not question.strip():
                raise InvalidBinding(_("Give the original question when starting a direct Cube Run."))
            require_space(caller, space)
            run = Run(
                id=new_id("run"), title=title, caller=caller, space=space, origin="mcp",
                author=author, plan=AnalysisPlan(question=question, scope=scope),
                direct_queries=[DirectQueryRecord(spec=spec)],
                running=RunningJob(kind="direct_query"),
            )
            self._prepare_scope(run, scope)
            await self.store.save(run)
        else:
            async with self._scope_locks.setdefault(run_id, asyncio.Lock()):
                run = await self._owned(run_id, caller)
                self._require_direct_continuation(run)
                if (question is not None and question != run.plan.question) or title is not None or space is not None:
                    raise InvalidBinding(_("Continue the original Run using only its ID and the next query."))
                limit = query_limit(run, self.policy)
                if len(run.direct_queries) >= limit or remaining_queries(run, self.policy) <= 0:
                    raise QueryBudgetExceeded(_("The query budget ({limit}) is used up", limit=limit), limit=limit)
                run.direct_queries.append(DirectQueryRecord(id=f"query_{len(run.direct_queries) + 1}", spec=spec))
                # Periods and filters belong to each query once the Run contains more than one.
                run.plan.scope.clear()
                run.scope_resolution.clear()
                run.status, run.running = "open", RunningJob(kind="direct_query")
                run.error = run.conclusion = run.finished_at = None
                await self.store.save(run)

        async def body(current: Run):
            record = current.direct_query
            ctx = await create_context(self.provider, self.store, self.policy, creds, current, query_scope=scope)
            dataset = await ctx.dataset(record.spec, with_sql=True, label=f"direct_cube:{record.id}")
            if not dataset.provenance or any(not query.compiled_sql for query in dataset.provenance):
                error = CapabilityMissing(_("Cube did not return compiled SQL for this query."))
                current.query_attempts[-1].status = "failed"
                current.query_attempts[-1].error_code = error.code
                raise error
            columns = [
                ArtifactColumn(name=column.ref, ref=column.ref, role=column.role, granularity=column.granularity)
                for column in dataset.columns
            ]
            rows = [
                dict(zip((column.name for column in columns), row, strict=True))
                for row in dataset.rows
            ]
            record.result = Result(
                status="success", run_id=current.id,
                primary=Artifact(type="table", data=rows, columns=columns),
                provenance=Provenance(semantic_refs=spec_members(record.spec), queries=dataset.provenance),
                warnings=[_("The row limit was reached. The result may omit some groups.")]
                if any(query.retrieval_complete is False for query in dataset.provenance) else [],
            )
            current.status, current.finished_at = "completed", _now()
            current.ensure_conclusion()

        try:
            await self._run_job(run.id, body, wait)
        except Exception:
            # Return the recorded failure with its Run link even when the job
            # fails inside the caller's wait window.
            failed = await self.store.get(run.id)
            if not failed.error:
                raise
            return failed
        return await self.store.get(run.id)

    async def recover(self) -> int:
        """Jobs don't survive a restart: mark runs left running as interrupted (called at startup)."""
        runs = await self.store.running()
        for run in runs:
            run.error = {
                "code": "INTERRUPTED",
                "message": _(
                    "The server restarted and interrupted this run. Please request it again"
                ),
            }
            if run.running.kind != "step":
                run.status, run.finished_at = "failed", _now()
            if run.running.kind == "direct_query" and run.direct_query:
                run.direct_query.error = run.error
            run.running = None
            run.active_step = None
            for record in run.steps:
                if record.skill:
                    for query in record.skill.queries:
                        if query.status == "running":
                            query.status = "interrupted"
                            query.error = {
                                "code": "INTERRUPTED",
                                "message": _("Server restarted during this Skill query; use a new query ID to retry."),
                            }
                            query.finished_at = _now()
            for attempt in run.query_attempts:
                if attempt.status == "running":
                    attempt.status, attempt.error_code = "interrupted", "INTERRUPTED"
            await self.store.save(run)
        return len(runs)

    # ── access ────────────────────────────────────────────────────────────
    async def get(self, creds: Credentials, caller: CallerInfo, run_id: str) -> Run:
        run = await visible_run(self.store, self.provider, creds, caller, run_id)
        if run.caller.subject != caller.subject:
            require_space(caller, run.space or (run.recipe_snapshot.space if run.recipe_snapshot else None))
        return run

    async def list(
        self, caller: CallerInfo, limit: int = 50, recipe: str | None = None
    ) -> list[Run]:
        return await self.store.list(limit, recipe, subject=caller.subject)

    async def share(self, caller: CallerInfo, run_id: str, subjects: list[str]) -> Run:
        async with self._scope_locks.setdefault(run_id, asyncio.Lock()):
            run = await self._owned(run_id, caller)
            if run.direct_queries and run.running:
                raise RunBusy(_("Wait for the active query to finish."), run_id=run_id)
            run.shared_with = sorted(set(subjects))
            await self.store.save(run)
            return run

    async def rename(self, caller: CallerInfo, run_id: str, title: str, base_revision: int) -> Run:
        from ..core.titles import RunTitle
        from pydantic import TypeAdapter
        from .errors import RunTitleConflict

        async with self._scope_locks.setdefault(run_id, asyncio.Lock()):
            run = await self._owned(run_id, caller)
            if run.running:
                raise RunBusy(_("Wait for the current analysis to finish before renaming its run"), run_id=run_id)
            if run.title_revision != base_revision:
                raise RunTitleConflict(_("The title has changed. Reload the record and try again."), run_id=run_id)
            run.title = TypeAdapter(RunTitle).validate_python(title)
            run.title_revision += 1
            await self.store.save(run)
            return run

    async def revise_conclusion(self, caller, run_id, conclusion, base_revision, reason, author=None):
        async with self._scope_locks.setdefault(run_id, asyncio.Lock()):
            run = await self._owned(run_id, caller)
            if run.running or run.active_skill_step or run.status != 'completed':
                raise RunBusy(_("Complete the analysis before reviewing its conclusion."))
            if run.direct_queries and (not run.conclusion or run.conclusion.source != "caller"):
                raise InvalidBinding(_("Complete the analysis before reviewing its conclusion."))
            if len(run.conclusion_history) != base_revision:
                from .errors import RunConclusionConflict
                raise RunConclusionConflict(_("The conclusion has changed. Reload before reviewing."))
            from .goals import validate_outcomes
            validate_outcomes(run, conclusion)
            if any(not f.step_indices for f in conclusion.findings):
                raise InvalidBinding(_("Conclusion evidence must reference recorded step indices"))
            if any(index < 0 or index >= len(run.steps) for f in conclusion.findings for index in f.step_indices):
                raise InvalidBinding(_("Conclusion evidence must reference recorded step indices"))
            run.conclusion_history.append({'conclusion':run.conclusion.model_dump(mode='json') if run.conclusion else None,
                'summary':run.summary, 'conclusion_author':run.conclusion_author.model_dump(mode='json') if run.conclusion_author else None, 'by':caller.subject, 'at':_now().isoformat(), 'reason':reason})
            run.conclusion = conclusion.model_copy(update={'source':'caller'})
            run.conclusion_author = author
            run.summary = conclusion.answer
            await self.store.save(run)
            return run

    async def delete(self, caller: CallerInfo, run_id: str) -> None:
        async with self._scope_locks.setdefault(run_id, asyncio.Lock()):
            run = await self._owned(run_id, caller)
            if run.running:
                raise RunBusy(
                    _("Wait for the current analysis to finish before deleting its run"),
                    run_id=run_id,
                )
            await self.store.delete(run_id)

    async def _owned(self, run_id: str, caller: CallerInfo) -> Run:
        run = await owned_run(self.store, run_id, caller)
        require_space(caller, run.space or (run.recipe_snapshot.space if run.recipe_snapshot else None))
        return run

    # ── jobs ──────────────────────────────────────────────────────────────
    async def _run_job(self, run_id: str, body, wait: float | None):
        """Run body(run) in the background; (finished, value). A job error surfaces here when it
        finishes within the wait, and is always recorded on the run (run.error)."""

        async def job():
            run = await self.store.get(run_id)
            try:
                async with asyncio.timeout(self.policy.deadline_seconds):
                    return await body(run)
            except Exception as e:
                known = isinstance(e, DecisionLayerError)
                run.error = {
                    "code": e.code
                    if known
                    else "EXECUTION_TIMEOUT"
                    if isinstance(e, TimeoutError)
                    else "INTERNAL_ERROR",
                    "message": e.message
                    if known
                    else _(
                        "Execution timed out. The provider query may still be running; narrow the period before retrying."
                    )
                    if isinstance(e, TimeoutError)
                    else _("An internal error occurred while running"),
                    "details": e.details if known else {},
                }
                if run.running and run.running.kind != "step":
                    run.status, run.finished_at = "failed", _now()
                if run.running and run.running.kind == "direct_query" and run.direct_query:
                    run.direct_query.error = run.error
                if isinstance(e, TimeoutError):
                    raise ExecutionDeadlineExceeded(run.error["message"]) from e
                raise
            finally:
                run.running = None
                run.active_step = None
                await self.store.save(run)

        return await self.jobs.settle(self.jobs.submit(job), wait)

    # ── internals ─────────────────────────────────────────────────────────
    async def _pipeline(self, creds: Credentials, run: Run) -> None:
        from ..recipes.handoffs import infer_port_handoffs
        from ..recipes.wiring import infer_ranked_handoff, wiring_request

        gate = inventory_check(run.recipe_snapshot)
        checked_inventory = False
        skipped = False
        for index, saved_step in enumerate(run.recipe_snapshot.steps):
            step = saved_step
            producer = bool(gate and step.id == gate.step_id)
            if gate and not checked_inventory:
                step = step.model_copy(update={"goal_ids": list(gate.targets)})
            aliases = run.recipe_invocation.step_id_map if run.recipe_invocation else {}
            if aliases:
                step = step.model_copy(
                    update={
                        "id": aliases[saved_step.id or f"step_{index + 1}"],
                        "bindings": _recipe_aliases(saved_step.bindings, aliases),
                        "params": _recipe_aliases(saved_step.params, aliases),
                        "uses": [aliases.get(sid, sid) for sid in saved_step.uses],
                    }
                )
            if run.skill_preview_limit is not None and index > run.skill_preview_limit:
                run.status, run.finished_at = "completed", _now()
                run.ensure_conclusion()
                return
            if checked_inventory:
                decisions = inventory_decisions(run)
                if any(goal not in decisions or decisions[goal].status != "pass" for goal in step.goal_ids):
                    skipped = True
                    continue
            recorded = next(
                (r for r in run.steps if r.step.id == (step.id or f"step_{index + 1}")),
                None,
            )
            if recorded:
                if producer:
                    checked_inventory = True
                    continue
                if recorded.result.status == "success":
                    continue
                return
            try:
                step = infer_port_handoffs(run, step, index, self.registry)
                step, inferred = infer_ranked_handoff(run, step, index, self.registry)
                if self._open(run, step, inferred):
                    if gate:
                        raise InvalidBinding(_("A Recipe with required inventory checks needs fully bound steps."))
                    # The agent connects this step's open inputs with run_step, then the pipeline resumes (ADR-154).
                    step = step.model_copy(update={"id": step.id or f"step_{index + 1}"})
                    run.awaiting_wiring = wiring_request(run, step, index, self.registry, inferred)
                    return
                result = await self._execute(creds, run, step, origin="recipe")
            except (
                DecisionLayerError
            ) as e:  # a Recipe that can't run as written is a failed run, recorded
                result = Result(status="failed", warnings=[e.message])
                if producer:
                    result.provenance.method = method_ref(step.method, step.method_version)
                record = _record(step, result, _now())
                if producer and run.recipe_invocation:
                    record.invocation_id = run.recipe_invocation.id
                run.steps.append(record)
                if not producer:
                    run.status, run.finished_at = "failed", _now()
                    break
            if producer:
                result.validation = [
                    value for value in result.validation if value.validator != INVENTORY_VALIDATOR
                ] + inventory_results(gate, result)
                checked_inventory = True
                continue
            if result.status != "success":
                if run.draft_trial and result.status in ("failed", "refused"):
                    run.status, run.finished_at = "failed", _now()
                break
        else:
            if run.recipe_invocation:
                run.recipe_invocation.completed = not skipped
            if run.preview or (run.origin != "mcp" and not run.interactive):
                run.status, run.finished_at = "completed", _now()
        run.ensure_conclusion()

    async def _preview_steps(
        self, creds: Credentials, run: Run, step_index: int
    ) -> None:
        from ..recipes.wiring import fixed_parameters, missing_required_filters

        run.validation = await self._recipe_validators(creds, run)
        recipe = run.recipe_snapshot
        agent_selects = any(ref.select == "agent" for ref in recipe.selections.values())
        steps = recipe.steps[:step_index + 1]
        inferred_choices = not recipe.selections and any(
            (step.uses or (step.purpose or "").strip())
            and missing_required_filters(step, self.registry.get(step.method, step.method_version).manifest,
                                         fixed_parameters(recipe, step))
            for step in steps
        )
        planned_ports = any(
            spec.result_port
            for step in steps for spec in self.registry.get(step.method, step.method_version).manifest.parameters.values()
        )
        if (agent_selects or inferred_choices or planned_ports) and not run.recipe_invocation:
            run.recipe_invocation = RecipeInvocation(recipe=recipe_ref(recipe.name, recipe.version))
        if inventory_check(recipe) or agent_selects or inferred_choices or planned_ports or any(
            self.registry.get(
                step.method, step.method_version
            ).manifest.agent_executable
            for step in steps
        ):
            run.skill_preview_limit = step_index
            await self._pipeline(creds, run)
            return
        for step in run.recipe_snapshot.steps[: step_index + 1]:
            result = await self._execute(creds, run, step, origin="recipe")
            if result.status != "success":
                if run.draft_trial:
                    run.status, run.finished_at = "failed", _now()
                    run.ensure_conclusion()
                    return
                break
        run.status, run.finished_at = "completed", _now()
        run.ensure_conclusion()

    def _enforce(
        self,
        run: Run,
        step: PlanStep,
        *,
        check_budget: bool = True,
        check_step_limit: bool = True,
    ) -> None:
        enforce_step(
            self.registry,
            self.policy,
            run,
            step,
            check_budget=check_budget,
            check_step_limit=check_step_limit,
        )

    def _declared_period(self, recipe) -> str | None:
        """last_complete_week / last_complete_month when every whole-period table of the Recipe agrees."""
        if not recipe or recipe.mode != "pipeline":
            return None
        units = set()
        for step in recipe.steps:
            try:
                manifest = self.registry.get(step.method, step.method_version).manifest
            except DecisionLayerError:
                continue
            units.update(spec.whole_period for spec in manifest.data_inputs.values() if spec.whole_period)
        return {"week": "last_complete_week", "month": "last_complete_month"}.get(units.pop()) if len(units) == 1 else None

    def _open(self, run: Run, step: PlanStep, inferred=None) -> bool:
        from ..recipes.wiring import fixed_parameters, open_inputs, pending_agent_selections

        try:
            manifest = self.registry.get(step.method, step.method_version).manifest
        except DecisionLayerError:
            return False  # an uninstalled Method fails as written
        return bool(open_inputs(step, manifest, fixed_parameters(run.recipe_snapshot, step))
                    or pending_agent_selections(run, step, inferred))

    async def _wire(self, creds, run: Run, step: PlanStep, wait, author, selection_choices):
        """Run the Recipe step the agent connected, then continue the pipeline."""
        from ..recipes.handoffs import infer_port_handoffs
        from ..recipes.wiring import infer_ranked_handoff, record_agent_selections, wire

        if run.status != "open":
            raise RunClosed(_("The run is already {status}", status=run.status), run_id=run.id)
        if run.running:
            raise RunBusy(_("The previous step is still running. Request the next step when it has finished"), run_id=run.id)
        request = run.awaiting_wiring
        index = request["step_index"]
        saved = run.recipe_snapshot.steps[index]
        aliases = run.recipe_invocation.step_id_map if run.recipe_invocation else {}
        if aliases:
            saved = saved.model_copy(update={"bindings": _recipe_aliases(saved.bindings, aliases),
                                             "params": _recipe_aliases(saved.params, aliases),
                                             "uses": [aliases.get(sid, sid) for sid in saved.uses]})
        saved = saved.model_copy(update={"id": request["step_id"]})
        saved = infer_port_handoffs(run, saved, index, self.registry)
        saved, inferred = infer_ranked_handoff(run, saved, index, self.registry)
        manifest = self.registry.get(saved.method, saved.method_version).manifest
        wired = wire(run, request, saved, step, manifest, inferred)
        self._enforce(run, wired)
        chosen = record_agent_selections(run, saved, selection_choices, set(request.get("selections", {})), inferred)
        if chosen:
            run.recipe_invocation.selection_choices.update(chosen)
        run.running, run.error = RunningJob(kind="step", method=wired.method), None
        run.active_step = wired.model_copy(deep=True)
        await self.store.save(run)

        async def body(current: Run):
            result = await self._execute(creds, current, wired, origin="recipe", author=author)
            record = next((r for r in reversed(current.steps) if r.step.id == wired.id), None)
            if record:
                record.agent_wired = True
            current.awaiting_wiring = None
            if result.status == "success":
                await self._pipeline(creds, current)
            return result

        _done, result = await self._run_job(run.id, body, wait)
        return await self.store.get(run.id), result

    async def _execute(
        self,
        creds: Credentials,
        run: Run,
        step: PlanStep,
        origin: Literal["recipe", "request"] = "request",
        author: ExecutionAuthor | None = None,
    ) -> Result:
        return await execute_step(
            self.registry, self.policy, self._context, creds, run, step, origin, author
        )

    async def _context(self, creds: Credentials, run: Run) -> ExecutionContext:
        return await create_context(self.provider, self.store, self.policy, creds, run)

    async def _check_compiled_recipe(self, recipe: Recipe, creds: Credentials) -> None:
        from ..recipes.compiler import natural_recipe, verify_identity
        from ..recipes.drift import check_catalog

        if natural_recipe(recipe, self.registry):
            verify_identity(recipe, self.registry)
            refresh = getattr(self.provider, "refresh_catalog", None) or self.provider.discover
            check_catalog(recipe, await refresh(creds))

    async def _recipe_validators(
        self, creds: Credentials, run: Run
    ) -> list[ValidationResult]:
        rec, out = run.recipe_snapshot, []
        date_range = (
            tuple(run.plan.scope["date_range"])
            if run.plan.scope.get("date_range")
            else None
        )
        for ref in rec.validators:
            if ref.name == "complete_period":
                out.append(v.complete_period(date_range))
            elif ref.name == "freshness":
                ctx = await self._context(creds, run)
                try:
                    out.append(
                        await v.freshness(
                            ctx,
                            rec.semantic_scope.primary_metric,
                            date_range,
                            **(
                                {"tolerance_days": ref.params["tolerance_days"]}
                                if "tolerance_days" in ref.params
                                else {}
                            ),
                        )
                    )
                finally:
                    run.validation_queries.extend(ctx.queries)
            elif ref.name != INVENTORY_VALIDATOR:
                out.append(
                    ValidationResult(
                        validator=ref.name,
                        status="warning",
                        code="UNKNOWN_VALIDATOR",
                        message=_("Skipped unknown validator '{name}'", name=ref.name),
                    )
                )
        return out


def _period_expressions(recipe: Recipe) -> list[str]:
    found: list[str] = []

    def walk(value):
        if isinstance(value, dict):
            if value.get("source") == "period" and isinstance(value.get("expression"), str):
                found.append(value["expression"])
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    for step in recipe.steps:
        walk(step.params)
    found += list(recipe.periods.values())
    return list(dict.fromkeys(found))


def _resolved(rec: Recipe | None) -> dict[str, str]:
    return {"primary_metric": rec.semantic_scope.primary_metric} if rec and rec.semantic_scope.primary_metric else {}


def _recipe_aliases(value, aliases):
    if isinstance(value, str) and value.startswith("$steps."):
        parts = value.split(".")
        parts[1] = aliases.get(parts[1], parts[1])
        return ".".join(parts)
    if isinstance(value, list):
        return [_recipe_aliases(item, aliases) for item in value]
    if isinstance(value, dict):
        mapped = {key: _recipe_aliases(item, aliases) for key, item in value.items()}
        if mapped.get("source") == "step":
            mapped["step_id"] = aliases.get(mapped["step_id"], mapped["step_id"])
        return mapped
    return value


def _now() -> datetime:
    return datetime.now(timezone.utc)
