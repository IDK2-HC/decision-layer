"""Runs HTTP routes; analytical work stays in the canonical engine."""
from __future__ import annotations
from ..runs.skills import SkillQueryRequest, SkillFinishRequest
from fastapi import Depends, Query, Request
from fastapi.responses import JSONResponse, Response
from ..i18n import _
from ..core.models import PlanStep, Result, Run
from ..recipes.from_run import RecipeCandidate, RunPromotionError, candidate_from_run, runtime_candidate_from_run
from ..service import MethodProposalRequest, RunCompleteRequest, RunScopeRequest, RunShareRequest, RunStartRequest, RunStepRequest, RunUseRecipeRequest
from ..service import BlockedAnalysisRequest, DirectCubeRequest, RemediationCreateRequest, RemediationReviewRequest, RemediationCheckRequest, RemediationRetryRequest
from ..runs import remediation
from ..runs.check_evidence import RunResponse, run_response
from fastapi import APIRouter
from .agent import require_agent_execution
from .dependencies import Caller, Creds, JobFailed, NoResult, accepted, run_origin, waited, require_recipe_permission

from ..service import RunTitleRequest, RunConclusionReview
from ..recipes.authoring import check_recipe_semantics

def create_router(settings, provider, recipes, engine):
    registry = engine.registry
    router = APIRouter()
    @router.post("/runs", dependencies=[Depends(require_agent_execution)], response_model=Run, responses={202: {"description": "pipeline still running"}})
    async def run_start(req: RunStartRequest, creds: Creds, caller: Caller, request: Request, wait: float | None = None):
        """Start a Run. A pipeline Recipe executes right away (202 with the run while it is still running);
        an investigation Recipe waits for steps."""
        run = await engine.start(creds, caller, recipe=req.recipe, question=req.question, scope=req.scope.as_dict(),
                                 wait=waited(settings, wait), origin=run_origin(request), author=req.author,
                                 goals=req.goals, recipe_selection=req.recipe_selection,
                                 recipe_review=req.recipe_review, interactive=req.interactive, guide=req.guide, space=req.space, title=req.title)
        return JSONResponse(status_code=202, content=run.model_dump(mode="json")) if run.running else run

    @router.post("/runs:query-cube", dependencies=[Depends(require_agent_execution)],
                 response_model=RunResponse, responses={202: {"description": "query still running"}})
    async def direct_cube_query(req: DirectCubeRequest, creds: Creds, caller: Caller, wait: float | None = None):
        run = await engine.query_cube(
            creds, caller, req.spec, question=req.question, title=req.title,
            space=req.space, run_id=req.run_id, author=req.author, wait=waited(settings, wait),
        )
        result = run_response(run)
        return JSONResponse(status_code=202, content=result.model_dump(mode="json")) if run.running else result

    @router.get("/runs", response_model=list[Run])
    async def runs_list(caller: Caller, limit: int = 50, recipe: str | None = None) -> list[Run]:
        """The caller's own runs, newest first."""
        return await engine.list(caller, limit, recipe)

    @router.post("/analyses:blocked", dependencies=[Depends(require_agent_execution)], response_model=Run)
    async def analysis_blocked(req: BlockedAnalysisRequest, caller: Caller, request: Request):
        """Record an unanswered question and proposed improvements, without executing a query."""
        return await remediation.record_blocked(engine, caller, req, run_origin(request))

    @router.post("/runs/{run_id}/method-proposal")
    async def run_method_proposal(run_id: str, req: MethodProposalRequest, caller: Caller):
        from ..runs.proposals import method_proposal
        run = await engine._owned(run_id, caller)
        return method_proposal(run, req, settings.issue_repository)

    @router.post("/runs/{run_id}:use-recipe", dependencies=[Depends(require_agent_execution)], response_model=Run)
    async def run_use_recipe(run_id: str, req: RunUseRecipeRequest, creds: Creds, caller: Caller, wait: float | None = None):
        run = await engine.use_recipe(creds, caller, run_id, req.recipe, req.selection, req.inputs, waited(settings, wait))
        return JSONResponse(status_code=202, content=run.model_dump(mode="json")) if run.running else run

    @router.get("/runs/{run_id}/recipe-candidate", response_model=RecipeCandidate)
    async def run_recipe_candidate(run_id: str, creds: Creds, caller: Caller, indices: list[int] | None = Query(None)) -> RecipeCandidate:
        run = await engine._owned(run_id, caller)
        space = run.recipe_snapshot.space if run.recipe_snapshot else run.space
        require_recipe_permission(settings, caller, space=space)
        if indices is None and (run.status != "completed" or run.running):
            raise RunPromotionError(_("Choose a completed analysis as the Recipe source."))
        candidate = (candidate_from_run(run, indices, registry=registry) if indices is not None
                     else runtime_candidate_from_run(run, registry=registry))
        candidate.recipe.space = space
        await check_recipe_semantics(candidate.recipe, provider, creds)
        return candidate

    @router.get("/runs/{run_id}", response_model=RunResponse)
    async def run_get(run_id: str, creds: Creds, caller: Caller) -> RunResponse:
        return run_response(await engine.get(creds, caller, run_id))

    @router.post("/runs/{run_id}/remediations", response_model=Run)
    async def remediation_create(run_id: str, req: RemediationCreateRequest, caller: Caller):
        return await remediation.create(engine, caller, run_id, req)

    @router.put("/runs/{run_id}/remediations/{item_id}", response_model=Run)
    async def remediation_review(run_id: str, item_id: str, req: RemediationReviewRequest, caller: Caller):
        return await remediation.review(engine, caller, run_id, item_id, req)

    @router.post("/runs/{run_id}/remediations/{item_id}:check", response_model=Run)
    async def remediation_check(run_id: str, item_id: str, req: RemediationCheckRequest, creds: Creds, caller: Caller):
        return await remediation.recheck(engine, creds, caller, run_id, item_id, req)

    @router.post("/runs/{run_id}/remediations/{item_id}:retry", dependencies=[Depends(require_agent_execution)], response_model=Run)
    async def remediation_retry(run_id: str, item_id: str, req: RemediationRetryRequest, creds: Creds,
                                caller: Caller, request: Request, wait: float | None = None):
        run = await remediation.retry(engine, creds, caller, run_id, item_id, req, run_origin(request), waited(settings, wait))
        return JSONResponse(status_code=202, content=run.model_dump(mode="json")) if run.running else run

    @router.put("/runs/{run_id}/scope", dependencies=[Depends(require_agent_execution)], response_model=Run)
    async def run_scope(run_id: str, req: RunScopeRequest, creds: Creds, caller: Caller, wait: float | None = None):
        run = await engine.set_scope(creds, caller, run_id, req.scope.as_dict(), req.base_revision, waited(settings, wait))
        return JSONResponse(status_code=202, content=run.model_dump(mode="json")) if run.running else run

    @router.delete("/runs/{run_id}", status_code=204)
    async def run_delete(run_id: str, caller: Caller) -> Response:
        await engine.delete(caller, run_id)
        return Response(status_code=204)

    @router.patch("/runs/{run_id}/title", response_model=Run)
    async def run_title(run_id: str, req: RunTitleRequest, caller: Caller) -> Run:
        return await engine.rename(caller, run_id, req.title, req.base_revision)

    @router.post("/runs/{run_id}/conclusion-reviews", response_model=RunResponse)
    async def conclusion_review(run_id: str, req: RunConclusionReview, caller: Caller) -> RunResponse:
        return run_response(await engine.revise_conclusion(caller, run_id, req.conclusion, req.base_revision, req.reason, req.author))

    @router.get("/runs/{run_id}/result", response_model=Result, responses={202: {"description": "still running"}})
    async def run_result(run_id: str, creds: Creds, caller: Caller):
        """The latest step's Result — 202 while a job runs, the recorded error if the job failed."""
        run = await engine.get(creds, caller, run_id)
        if run.running:
            return accepted(run)
        if run.error:
            raise JobFailed(run.error)
        if run.needs_input:
            return Result(status="needs_input", run_id=run.id, needs_input={**run.needs_input, "scope_revision": run.scope_revision})
        if run.direct_query and run.direct_query.result:
            return run.direct_query.result
        if not run.steps:
            raise NoResult(_("No step has run yet"), run_id=run_id)
        return run.steps[-1].result

    @router.post("/runs/{run_id}/steps", dependencies=[Depends(require_agent_execution)], response_model=Result, responses={202: {"description": "still running"}})
    async def run_step(run_id: str, req: RunStepRequest, creds: Creds, caller: Caller, wait: float | None = None):
        values = req.model_dump(exclude={"author", "measures", "dimensions", "entity", "selection_choices"})
        maps = {"measures": req.measures, "dimensions": req.dimensions, "entity": req.entity} if req.measures or req.dimensions or req.entity else None
        run, result = await engine.step(creds, caller, run_id, PlanStep(**values), wait=waited(settings, wait), author=req.author,
                                        input_maps=maps, selection_choices=req.selection_choices)
        return result if result is not None else accepted(run)

    @router.post("/runs/{run_id}/steps/{step_id}/queries", dependencies=[Depends(require_agent_execution)])
    async def skill_query(run_id: str, step_id: str, req: SkillQueryRequest, creds: Creds, caller: Caller, wait: float | None = None):
        run, query = await engine.skill_query(creds, caller, run_id, step_id, req, wait=waited(settings, wait))
        return query if query is not None else accepted(run)

    @router.post("/runs/{run_id}/steps/{step_id}:finish", dependencies=[Depends(require_agent_execution)], response_model=RunResponse)
    async def finish_skill(run_id: str, step_id: str, req: SkillFinishRequest, creds: Creds, caller: Caller, wait: float | None = None):
        run = await engine.finish_skill(creds, caller, run_id, step_id, req, wait=waited(settings, wait))
        result = run_response(run)
        return JSONResponse(status_code=202, content=result.model_dump(mode="json")) if run.running else result

    @router.post("/runs/{run_id}:complete", dependencies=[Depends(require_agent_execution)], response_model=RunResponse)
    async def run_complete(run_id: str, req: RunCompleteRequest, caller: Caller) -> RunResponse:
        return run_response(await engine.complete(caller, run_id, req.summary, req.conclusion, req.author, req.calculations))

    @router.post("/runs/{run_id}:share", response_model=Run)
    async def run_share(run_id: str, req: RunShareRequest, caller: Caller) -> Run:
        """Owner only. Replaces the read-only share list; "*" = any authenticated caller."""
        return await engine.share(caller, run_id, req.subjects)

    return router
