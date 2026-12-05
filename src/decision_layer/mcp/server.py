"""Decision Layer tools dispatch through the authenticated MCP transport."""

from __future__ import annotations

import asyncio
import contextvars
import logging
import time
from typing import Any, Literal
from urllib.parse import quote

import httpx
from pydantic import Field, model_validator
from mcp.server.mcpserver import Context, MCPServer
from starlette.types import ASGIApp

from ..core.models import (
    AgentSelectionChoice,
    AnalysisGoal,
    ExecutionAuthor,
    Recipe,
    RecipeReview,
    RecipeSelection,
    RunConclusion,
)
from ..core.titles import RunTitle
from ..core.periods import PeriodChoice
from ..methods.assets import MethodWriteRequest
from ..service import (
    BlockedAnalysisRequest,
    RemediationCreateRequest,
    RemediationRetryRequest,
    RunConclusionReview,
    ScopeIn,
)

from .presentation import (
    _running,
    _running_or,
    _compact_result,
    _compact_skill,
    _skill_result_summary,
    _skill_query_page,
    _compact_run,
)

from ..env import env
from ..i18n import _, negotiate, set_locale

# the MCP server speaks one language per process: DL_LOCALE (e.g. ko), default en
LOCALE = negotiate(env("DL_LOCALE"))
set_locale(LOCALE)

from .instructions import DOCS, SECTIONS

# Deployment / experiment knobs (ADR-032):
#   DL_MCP_METHODS   comma list of Methods to expose (default: all)
#   DL_MCP_RECIPES   "off" disables Recipe execution and authoring
#   DL_MCP_PROFILE   "extended" also exposes maintenance and remediation tools
#   DL_MCP_RULES     "relaxed" (default, ADR-032): simple arithmetic allowed, judgements only from results;
#                           "strict": numbers only as returned
METHODS = {m.strip() for m in env("DL_MCP_METHODS", "").split(",") if m.strip()}
RECIPES = env("DL_MCP_RECIPES", "on").lower() != "off"
EXTENDED = env("DL_MCP_PROFILE", "default").lower() == "extended"
RULES = env("DL_MCP_RULES", "relaxed").lower()


def allowed(method: str) -> bool:
    return not METHODS or method in METHODS


def instructions() -> str:
    rules = (
        _(SECTIONS["rules"])
        + "\n"
        + _(SECTIONS["periods"])
        + "\n"
        + _(SECTIONS["numbers_strict" if RULES == "strict" else "numbers_relaxed"])
    )
    parts = [
        _(SECTIONS["intro"]),
        _(SECTIONS["discovery"]),
        _("Write user-facing purposes, findings and conclusions in {language} unless the user requests another language. Keep semantic identifiers, queries and source code unchanged.",
          language=_("Korean") if LOCALE == "ko" else _("English")),
        _(
            "Start one Run with the original question. Execute every Method with run_step on that run_id, supplying a purpose. Finish with complete_run and evidence-linked findings. Even a single Method needs a Run."
        ),
        *(
            [_(SECTIONS["proceed"]), _(SECTIONS["routing"]), _(SECTIONS["reuse"])]
            + [_(SECTIONS["recipe_discovery_fallback"])]
            if RECIPES
            else []
        ),
        _(SECTIONS["record_question"]),
        _(SECTIONS["analysis_limits"]),
        _(SECTIONS["conclude"]),
        _(SECTIONS["attribution"]),
        rules,
        _(SECTIONS["method_selection"]),
    ]
    if not RECIPES:
        parts.append(
            _(
                "Recipe execution is disabled in this client profile. Use find_recipes to review candidates and record skipped recipe_review reasons before starting with registered Methods."
            )
        )
    if EXTENDED:
        parts.append(
            "Extended profile: use report_analysis_blocked for a blocked investigation that needs a Run or semantic improvement proposal. For existing Runs, use recorded evidence and leave unknown references unset."
        )
    parts.append(
        "Skill Method query stages are agent-executed. Start them with run_step, or start a Recipe that pauses at its first Skill. When needs_input.reason_code is AGENT_EXECUTION_REQUIRED, read its core_guide (shared execution protocol) and guide (analysis procedure), and use run_skill_query then finish_skill_step; do not ask the user to execute tools. get_run includes the active Skill, bound inputs and per-query logs. Finish resumes the next Recipe step automatically, including Python calculations. Never start another step while a Skill is active. Export observed selections by query_id/row/dimension; preserve selected_group.evidence.filters for subsequent populations. Reading prose is not validation; only actual query checks are verified. get_method provides authoring, cube-query and analysis-core references. Use list_methods for the installed Methods; removed names and versions cannot be executed."
    )
    parts.append(
        "Every Recipe Run: when a step stops, never guess or substitute another calculation; report the stopped step and its reason. When the question names no period, start the Recipe without one; the server applies the period its tools declare (for example the last closed week) or asks for it."
    )
    parts.append(
        "A Recipe step can leave its inputs to you (AGENT_WIRING_REQUIRED, awaiting_wiring in the Run). Connect it with run_step using that step_id and method: follow its instruction, bind every @-named field, keep its fixed inputs, pass dates as the Recipe's named periods ({\"source\": \"input\", \"name\": ...}) and read earlier results by reference, never by copying values: rows of an earlier table ({\"source\": \"rows\", \"step_id\", \"column\", \"top\" or \"rows\"}) or a declared selection ({\"source\": \"step\", ...}) in its condition list. The server reads the values, records your choice and resumes the Recipe. If the step cannot be connected faithfully, finish the Run with the stop and its reason instead of substituting another analysis."
    )
    parts.append(
        "For ranked choices, read awaiting_wiring.selections for the actual candidates from this Run. The server may infer the source from the Method contracts and the step instruction. Call run_step with selection_choices: use each provided name as a key and send the selected ranks and a concrete reason tied to the instruction and observed results. The pipeline records and reuses the selection in later steps when applicable."
    )
    parts.append(
        "For team analysis, inspect get_my_permissions and pass the appropriate space to start_analysis. Team guidance cannot override semantic definitions, access or execution checks."
    )
    return "\n\n".join(parts)


INSTRUCTIONS = instructions()
mcp = MCPServer(name="decision-layer", instructions=INSTRUCTIONS)
WAIT_SECONDS = 45  # per call; get_run(wait=True) can continue waiting


def extended_tool(**kwargs: Any):
    return mcp.tool(**kwargs) if EXTENDED else (lambda func: func)
logging.getLogger("httpx").setLevel(logging.WARNING)


REQUEST_TOKEN: contextvars.ContextVar[str | None] = contextvars.ContextVar("dl_mcp_token", default=None)
REQUEST_LOCALE: contextvars.ContextVar[str | None] = contextvars.ContextVar("dl_mcp_locale", default=None)
REQUEST_API: contextvars.ContextVar[tuple[ASGIApp, str] | None] = contextvars.ContextVar("dl_mcp_api", default=None)


def _client() -> httpx.AsyncClient:
    dispatch = REQUEST_API.get()
    if dispatch is None:
        raise RuntimeError("Decision Layer tools require an authenticated MCP transport.")
    app, base_url = dispatch
    headers = {"Accept-Language": REQUEST_LOCALE.get() or LOCALE, "X-Decision-Layer-Client": "mcp"}
    if token := REQUEST_TOKEN.get():
        headers["Authorization"] = f"Bearer {token}"
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=base_url,
        headers=headers,
    )

async def _call(method: str, path: str, **kwargs: Any) -> Any:
    async with _client() as c:
        r = await c.request(method, path, **kwargs)
    if r.status_code == 204:
        return {"status": "ok"}
    body = r.json()
    if r.status_code >= 400:
        return (
            body
            if isinstance(body, dict) and "error" in body
            else {"error": {"status": r.status_code, "body": body}}
        )
    return body


@mcp.tool(description=_(DOCS["save_method"]))
async def save_method(name: str, method: MethodWriteRequest) -> dict:
    if not allowed(name):
        return _not_exposed(name)
    return await _call("PUT", f"/methods/{quote(name, safe='')}/source",
                       json=method.model_dump(mode="json", exclude_unset=True))


@mcp.tool(description=_(DOCS["archive_method"]))
async def archive_method(name: str, base_version: str) -> dict:
    if not allowed(name):
        return _not_exposed(name)
    return await _call("DELETE", f"/methods/{quote(name, safe='')}", params={"base_version": base_version})


def _recipe_disabled() -> dict:
    return {"error": {"code": "RECIPE_NOT_EXPOSED", "message": "Recipes are not available in this MCP profile."}}


def _recipe_method_error(recipe: dict) -> dict | None:
    names = [step["method"] for step in recipe.get("steps", [])] + recipe.get("allowed_methods", [])
    if recipe.get("answer"):
        names.append(recipe["answer"]["method"])
    return next((_not_exposed(name) for name in names if not allowed(name)), None)


@mcp.tool(description=_(DOCS["get_recipe"]))
async def get_recipe(name: str | None = None, version: str | None = None, from_run: str | None = None) -> dict:
    if not RECIPES:
        return _recipe_disabled()
    if (name is None) == (from_run is None) or from_run and version:
        return {"error": "Supply a Recipe name with an optional version, or the Run to use as a candidate."}
    if from_run is not None:
        result = await _call("GET", f"/runs/{quote(from_run, safe='')}/recipe-candidate")
        return _recipe_method_error(result.get("recipe", result)) or result
    path = f"/recipes/{quote(name, safe='')}"
    result = await _call("GET", path, **({"params": {"version": version}} if version else {}))
    return _recipe_method_error(result) or result


@mcp.tool(description=_(DOCS["save_recipe"]))
async def save_recipe(recipe: Recipe, base_version: str | None = None, note: str | None = None) -> dict:
    if not RECIPES:
        return _recipe_disabled()
    document = recipe.model_dump(mode="json")
    if error := _recipe_method_error(document):
        return error
    return await _call("PUT", f"/recipes/{quote(recipe.name, safe='')}", json={
        "recipe": document, "base_version": base_version, "note": note,
    })


@mcp.tool(description=_(DOCS["preview_recipe"]))
async def preview_recipe(name: str, version: str, scope: ScopeIn) -> dict:
    recipe = await get_recipe(name, version)
    if "error" in recipe:
        return recipe
    if recipe.get("mode") != "pipeline" or not recipe.get("steps"):
        return {"error": "Only a pipeline with steps can be previewed."}
    if scope.date_range is None:
        return {"error": "Specify the dates for the full Recipe preview."}
    body = {
        "recipe": Recipe.model_validate(recipe).model_dump(mode="json"),
        "step_index": len(recipe["steps"]) - 1,
        "scope": scope.model_dump(mode="json"),
    }
    return _running_or(await _call("POST", "/recipes:preview", json=body,
                                   params={"wait": WAIT_SECONDS}), _compact_run)


@mcp.tool(description=_(DOCS["archive_recipe"]))
async def archive_recipe(name: str, base_version: str) -> dict:
    if not RECIPES:
        return _recipe_disabled()
    recipe = await get_recipe(name, base_version)
    if "error" in recipe:
        return recipe
    return await _call("DELETE", f"/recipes/{quote(name, safe='')}", params={"base_version": base_version})


@mcp.tool(description="List your own recent Runs for reuse suggestions. Use get_run for a specific record. The list omits answers, raw data and query values.")
async def list_my_runs(limit: int = Field(default=10, ge=1, le=30)) -> dict:
    runs = await _call("GET", "/runs", params={"limit": limit})
    if isinstance(runs, dict):
        return runs
    return {"runs": [{
        "run_id": item["id"], "title": item.get("title"), "status": item["status"],
        "recipe": item["plan"].get("recipe"), "space": item.get("space"),
        "methods": [step["step"]["method"] for step in item["steps"]],
    } for item in runs if not item.get("preview")]}


@mcp.tool(description=_(DOCS["get_semantic_catalog"]))
async def get_semantic_catalog() -> dict:
    return await _call("GET", "/semantic/catalog")


@mcp.tool(description=_(DOCS["list_methods"]))
async def list_methods() -> dict:
    ms = await _call("GET", "/methods")
    if isinstance(ms, dict):
        return ms
    ms = [m for m in ms if not m.get("retired_by")]  # retired tools only serve past Runs
    return {
        "methods": [
            {
                "name": m["name"],
                "description": m["description"],
                "provides": m.get("provides", []),
                "implementation": m.get("implementation", "python"),
                "roles": {
                    k: r["kind"] + ("[]" if r["multiple"] else "")
                    for k, r in m["roles"].items()
                },
            }
            for m in ms
            if allowed(m["name"])
        ]
    }


@mcp.tool(description=_(DOCS["get_method"]))
async def get_method(name: str, version: str | None = None, source: bool = False) -> dict:
    if name in ("authoring", "cube-query", "analysis-core"):
        return await _call("GET", f"/method-guides/{name}")
    if not allowed(name):
        return _not_exposed(name)
    path = f"/methods/{quote(name, safe='')}"
    params = {"params": {"version": version}} if version else {}
    if source:
        return await _call("GET", path + "/source", **params)
    manifest = await _call("GET", path, **params)
    if manifest.get("implementation") == "skill" or manifest.get("has_guide"):
        version = manifest.get("version")
        params = {"params": {"version": version}} if version else {}
        manifest["guide"] = await _call("GET", path + "/guide", **params)
    return manifest


class MCPAnalysisGoal(AnalysisGoal):
    @model_validator(mode="before")
    @classmethod
    def accept_cached_goal_schema(cls, value):
        # Some installed clients still send the classification retired in ADR-145.
        if isinstance(value, dict) and "interpretation" in value:
            legacy = value["interpretation"]
            if legacy is None or legacy in ("association", "associational", "descriptive", "causal_conditional"):
                return {key: item for key, item in value.items() if key != "interpretation"}
        return value


class MCPRemediationRetryRequest(RemediationRetryRequest):
    goals: list[MCPAnalysisGoal] = Field(default_factory=list, max_length=12)


def _not_exposed(name: str) -> dict:
    return {
        "error": {
            "code": "METHOD_NOT_EXPOSED",
            "message": _("Method {name} is not available here", name=name),
        }
    }


@mcp.tool(
    description=_(
        "Find Recipe candidates from the original question and typed goals. Discover canonical refs with get_semantic_catalog. If a question-only search is empty, retry with grounded goals. Compare use_for, do_not_use_for and procedure before selecting. No suitable Recipe is a valid outcome."
    )
)
async def find_recipes(
    question: str,
    goals: list[MCPAnalysisGoal] | None = None,
    inputs: dict[str, Any] | None = None,
    limit: int = 20,
) -> dict:
    return await _call(
        "POST",
        "/recipes:search",
        json={
            "question": question,
            "goals": [goal.model_dump(mode="json") for goal in goals or []],
            "inputs": inputs or {},
            "limit": limit,
        },
    )


@extended_tool(description=_(DOCS["list_recipes"]))
async def list_recipes() -> dict:
    rs = await _call("GET", "/recipes")
    if isinstance(rs, dict):
        return rs
    available = []
    for recipe in rs:
        check = await _call("POST", "/recipes:validate?live=true", json=recipe)
        available.append(
            {
                "available": check.get("valid") is True,
                "unavailable_reason": check.get("error"),
            }
        )
    return {
        "recipes": [
            {
                "name": r["name"],
                "version": r["version"],
                "mode": r["mode"],
                "title": r.get("title") or "",
                "description": r["description"],
                "description_role": "source_question"
                if r.get("origin_runs")
                else "procedure",
                "objective": r["routing"].get("objective")
                or ("" if r.get("origin_runs") else r["description"]),
                "source_question": r.get("source_question")
                or (r["description"] if r.get("origin_runs") else None),
                **(
                    {"reuse": await _call("GET", f"/recipes/{r['name']}/reuse")}
                    if availability["available"]
                    else {}
                ),
                "use_for": r["routing"]["use_for"],
                "do_not_use_for": r["routing"]["do_not_use_for"],
                "primary_metric": r["semantic_scope"]["primary_metric"],
                "inputs": r.get("inputs", {}),
                **availability,
            }
            for r, availability in zip(rs, available)
        ],
        "guidance": "Availability checks references only, not relevance, joins or result validity. Use find_recipes for candidates, compare their objective with the question, and never rewrite provider references automatically.",
    }


def _author(author: ExecutionAuthor | None, ctx: Context | None) -> dict | None:
    data = author.model_dump(mode="json", exclude_none=True) if author else {}
    if ctx is not None:
        params = ctx.session.client_params
        if params and params.client_info:
            data.update(
                client_name=params.client_info.name,
                client_version=params.client_info.version,
                client_source="protocol",
            )
    return data or None


@extended_tool(
    description=_(
        "Use one pipeline Recipe inside an existing open Run. Supply the recorded goals it covers and a selection reason. Earlier query scope is preserved; conflicting shared filters require a new Run."
    )
)
async def use_recipe(
    run_id: str,
    recipe: str,
    selection: RecipeSelection,
    inputs: dict[str, Any] | None = None,
) -> dict:
    if not RECIPES:
        return _recipe_disabled()
    return _running_or(
        await _call(
            "POST",
            f"/runs/{run_id}:use-recipe",
            json={
                "recipe": recipe,
                "selection": selection.model_dump(mode="json"),
                "inputs": inputs or {},
            },
            params={"wait": WAIT_SECONDS},
        ),
        _compact_run,
    )


@mcp.tool(description=_(DOCS["start_analysis"]))
async def start_analysis(
    question: str,
    date_range: list[str] | None = None,
    time_dimension: str | None = None,
    filters: list[dict[str, Any]] | None = None,
    author: ExecutionAuthor | None = None,
    ctx: Context = None,
    period: PeriodChoice | None = None,
    *,
    goals: list[MCPAnalysisGoal],
    recipe_review: list[RecipeReview] | None = None,
    guide: str | None = None,
    space: str | None = None,
    title: RunTitle | None = None,
    recipe: str | None = None,
    recipe_selection: RecipeSelection | None = None,
    inputs: dict[str, Any] | None = None,
) -> dict:
    if recipe and not RECIPES:
        return _recipe_disabled()
    if recipe and METHODS:
        name, separator, version = recipe.removeprefix("recipe://").partition("@")
        selected = await get_recipe(name, version if separator else None)
        if "error" in selected:
            return selected
    body = {
        "title": title,
        "space": space,
        "recipe": recipe,
        "recipe_selection": recipe_selection.model_dump(mode="json") if recipe_selection else None,
        "guide": guide,
        "question": question,
        "author": _author(author, ctx),
        "goals": [goal.model_dump(mode="json") for goal in goals or []],
        "recipe_review": [item.model_dump(mode="json") for item in recipe_review or []],
        "scope": {
            "date_range": date_range,
            "time_dimension": time_dimension,
            "filters": filters or [],
            "inputs": inputs or {},
            "period": period.model_dump(mode="json") if period else None,
        },
    }
    return _running_or(await _call("POST", "/runs", json=body, params={"wait": WAIT_SECONDS}), _compact_run)


@mcp.tool(
    description="Resolve a pending analysis period and resume the same Run. Use dates supported by the user's request or conversation, a proposed relative period, or explicit all-period mode if server policy allows it. Do not claim user approval or bypass a refusal. Source labels are caller-reported evidence, not permission. If intent is unclear, ask the user. Use the base_revision returned by get_run. After execution starts, changing the period requires a new Run."
)
async def set_run_scope(
    run_id: str,
    base_revision: int,
    period: PeriodChoice,
    time_dimension: str | None = None,
) -> dict:
    scope = {"period": period.model_dump(mode="json")}
    if time_dimension is not None:
        scope["time_dimension"] = time_dimension
    return _running_or(
        await _call(
            "PUT",
            f"/runs/{run_id}/scope",
            json={"scope": scope, "base_revision": base_revision},
            params={"wait": WAIT_SECONDS},
        ),
        _compact_run,
    )


@mcp.tool(description=_(DOCS["run_step"]))
async def run_step(
    run_id: str,
    method: str,
    bindings: dict[str, str | list[str]] | None = None,
    params: dict[str, Any] | None = None,
    step_id: str | None = None,
    author: ExecutionAuthor | None = None,
    ctx: Context = None,
    exploration: bool = False,
    *,
    purpose: str,
    goal_ids: list[str],
    measures: dict[str, str | list[str]] | None = None,
    dimensions: dict[str, str | list[str]] | None = None,
    entity: str | None = None,
    selection_choices: dict[str, AgentSelectionChoice] | None = None,
) -> dict:
    if not allowed(method):
        return _not_exposed(method)
    body = {
        "id": step_id,
        "method": method,
        "purpose": purpose,
        "author": _author(author, ctx),
        "bindings": bindings or {},
        "params": params or {},
        "goal_ids": goal_ids or [],
        "exploration": exploration,
        "measures": measures or {},
        "dimensions": dimensions or {},
        "entity": entity,
        "selection_choices": {name: choice.model_dump(mode="json") for name, choice in (selection_choices or {}).items()},
    }
    out = _running_or(
        await _call(
            "POST", f"/runs/{run_id}/steps", json=body, params={"wait": WAIT_SECONDS}
        ),
        _compact_result,
    )
    if step_id and isinstance(out, dict) and out.get("status") not in (None, "running"):
        # A connected Recipe step resumes the pipeline; say what comes next.
        run = await _call("GET", f"/runs/{run_id}")
        if isinstance(run, dict) and "id" in run:
            compact = _compact_run(run)
            out["run_next"] = compact.get("next")
            if compact.get("awaiting_wiring"):
                out["awaiting_wiring"] = compact["awaiting_wiring"]
    return out


@mcp.tool(
    description="Execute one governed Cube query inside the active Skill step. This records the request, purpose, result, errors and provenance. Use the exact bound metric, Run period and inherited filters; inspect get_run for the active step. Returns at most 25 rows; use get_skill_query to read further pages before selecting an absolute query row. No SQL or Python is accepted."
)
async def run_skill_query(
    run_id: str,
    step_id: str,
    query_id: str,
    purpose: str,
    spec: dict[str, Any],
    period_role: Literal["current", "comparison"] = "current",
    author: ExecutionAuthor | None = None,
    ctx: Context = None,
) -> dict:
    return _running_or(
        await _call(
            "POST",
            f"/runs/{run_id}/steps/{step_id}/queries",
            json={
                "id": query_id,
                "purpose": purpose,
                "spec": spec,
                "period_role": period_role,
                "author": _author(author, ctx),
            },
            params={"wait": WAIT_SECONDS},
        ),
        _skill_query_page,
    )


@mcp.tool(
    description="Read one persisted Skill query, including request, status, checks, provenance summary and a page of actual rows. This never re-executes data access. Use absolute row indices (offset plus row index) in finish_skill_step. Full native query/SQL evidence remains in the Web Run. Limit is 1 to 100 rows; default 25."
)
async def get_skill_query(
    run_id: str, step_id: str, query_id: str, offset: int = 0, limit: int = 25
) -> dict:
    if offset < 0 or not 1 <= limit <= 100:
        return {
            "error": {
                "code": "INVALID_PAGE",
                "message": "Use offset >= 0 and limit between 1 and 100.",
            }
        }
    run = await _call("GET", f"/runs/{run_id}")
    if "id" not in run:
        return run
    for step in run.get("steps", []):
        if step["step"].get("id") == step_id:
            for query in (step.get("skill") or {}).get("queries", []):
                if query["id"] == query_id:
                    return _skill_query_page(query, offset, limit)
    return {
        "error": {
            "code": "SKILL_QUERY_NOT_FOUND",
            "message": "No recorded query matches this step and query ID.",
        }
    }


@mcp.tool(
    description="Complete or refuse the active Skill stage after inspecting its query evidence. An optional selection must reference a returned query row/dimension, never an invented value. When the Skill declares outputs (next.outputs in get_run), completing it requires outputs={name: {fields: {key: queried dimension ref}, rows: [{key: returned value, column: value}]}}: key values must appear in that field's returned rows, listed columns take one of their allowed values. Later steps read these tables. Completion resumes the next Recipe stage. If another Skill is waiting, follow its instructions; only finish the Run after all stages."
)
async def finish_skill_step(
    run_id: str,
    step_id: str,
    reason: str,
    status: Literal["completed", "refused"] = "completed",
    selection: dict[str, Any] | None = None,
    outputs: dict[str, Any] | None = None,
    author: ExecutionAuthor | None = None,
    ctx: Context = None,
) -> dict:
    return _running_or(
        await _call(
            "POST",
            f"/runs/{run_id}/steps/{step_id}:finish",
            json={
                "status": status,
                "reason": reason,
                "selection": selection,
                "outputs": outputs or {},
                "author": _author(author, ctx),
            },
            params={"wait": WAIT_SECONDS},
        ),
        _compact_run,
    )


@mcp.tool(description=_(DOCS["complete_run"]))
async def complete_run(
    run_id: str,
    conclusion: RunConclusion,
    summary: str | None = None,
    author: ExecutionAuthor | None = None,
    ctx: Context = None,
) -> dict:
    return _compact_run(
        await _call(
            "POST",
            f"/runs/{run_id}:complete",
            json={
                "summary": summary,
                "conclusion": conclusion.model_dump(mode="json")
                if conclusion
                else None,
                "author": _author(author, ctx),
            },
        )
    )


@extended_tool(
    description=_(
        "Prepare a GitHub Method proposal draft only when the user requests it. Requires a recorded method_missing goal. Supply explicitly public, anonymized text. Returns a review link; it does not submit an issue."
    )
)
async def prepare_method_proposal(
    run_id: str, goal_id: str, title: str, public_question: str, expected_result: str
) -> dict:
    return await _call(
        "POST",
        f"/runs/{run_id}/method-proposal",
        json={
            "goal_id": goal_id,
            "title": title,
            "public_question": public_question,
            "expected_result": expected_result,
        },
    )


@extended_tool(description=_(DOCS["share_run"]))
async def share_run(run_id: str, subjects: list[str]) -> dict:
    return _compact_run(
        await _call("POST", f"/runs/{run_id}:share", json={"subjects": subjects})
    )


@extended_tool(
    description="Record a proposed semantic-model improvement for a recorded Run goal. Include inspected API evidence and a short actionable proposal. When possible provide model_drafts with provider, title, YAML, basis and unresolved details. Use only API-confirmed information; never assume access to local files or warehouse columns. Use placeholders for unknown columns, model names, joins or grain and list them in unresolved. YAML is an unverified external-edit draft, never applied or executed here. Never invent refs; leave unknown requirement refs null. This does not change the semantic model or approve the proposal."
)
async def record_semantic_gap(run_id: str, proposal: RemediationCreateRequest) -> dict:
    return _compact_run(
        await _call(
            "POST",
            f"/runs/{run_id}/remediations",
            json=proposal.model_dump(mode="json"),
        )
    )


@extended_tool(
    description="Record an analysis that cannot answer all requested goals before replying to the user. No user instruction to create a Run or approve logging is needed. One call saves the original question, classified outcomes, evidence-based semantic proposals and conclusion and returns its Run link. For semantic gaps include concise actions and optional model_drafts (provider, title, YAML, basis, unresolved). Derive drafts only from inspected APIs, never local files or assumed warehouse columns. Mark unknown columns, model names, joins and grain with placeholders and unresolved details. Drafts are unverified, never executable here. Use an existing run_id for partial analyses. New records cannot claim supported answers without executed evidence. Missing definitions are caller-reported proposals, not verified facts. No queries, substitute analysis, model edits, approval or public issue submission occur."
)
async def report_analysis_blocked(
    request: BlockedAnalysisRequest,
    author: ExecutionAuthor | None = None,
    ctx: Context = None,
) -> dict:
    body = request.model_dump(mode="json", exclude_unset=True)
    body["author"] = _author(author or request.author, ctx)
    return _compact_run(await _call("POST", "/analyses:blocked", json=body))


@extended_tool(
    description="Refresh catalog metadata and check an owner-confirmed semantic improvement. Use its current revision from get_run. A metadata pass is not an analysis result or evidence of causal validity."
)
async def recheck_semantic_gap(
    run_id: str, remediation_id: str, base_revision: int
) -> dict:
    return _compact_run(
        await _call(
            "POST",
            f"/runs/{run_id}/remediations/{remediation_id}:check",
            json={"base_revision": base_revision},
        )
    )


@extended_tool(
    description="Start a linked new Run after owner review and a fresh catalog check. Keep the original question and goals. Select and review Recipes normally; without a Recipe, replan Methods using current data, never replay old literal selections. Existing scope is preserved unless explicitly changed. Previous conclusions remain unchanged."
)
async def retry_after_semantic_update(
    run_id: str, remediation_id: str, request: MCPRemediationRetryRequest
) -> dict:
    if not RECIPES and request.recipe:
        return {
            "error": {
                "code": "RECIPE_NOT_EXPOSED",
                "message": "Recipes are not available in this MCP profile.",
            }
        }
    return _running_or(
        await _call(
            "POST",
            f"/runs/{run_id}/remediations/{remediation_id}:retry",
            json=request.model_dump(mode="json", exclude_unset=True),
            params={"wait": WAIT_SECONDS},
        ),
        _compact_run,
    )


@mcp.tool(description=_(DOCS["get_run"]))
async def get_run(run_id: str, wait: bool = False) -> dict:
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        run = await _call("GET", f"/runs/{quote(run_id, safe='')}")
        if not wait or "id" not in run:
            return _compact_run(run)
        if not run.get("running"):
            if run.get("error"):
                return {"run_id": run_id, "status": "failed", "error": run["error"]}
            return _compact_run(run)
        if time.monotonic() >= deadline:
            return _running(run_id, run["running"])
        await asyncio.sleep(2)


@mcp.tool(description="Show the signed-in account's DL spaces, roles and groups sent to Cube. In shared deployments, use this before choosing a space for authoring or execution. This does not expose other users or impersonate accounts.")
async def get_my_permissions() -> dict:
    return await _call("GET", "/me/permissions")


@extended_tool(description="Read a team's deployed Skills. Earlier Note snapshots stay in historical Runs; new analyses use deployed tool files.")
async def get_team_context(space: str) -> dict:
    return await _call("GET", f"/spaces/{space}/context")


@extended_tool(description="List deployed common and team analysis instructions and Python functions. Tool definitions are maintained in Git project files; the server has no tool proposal, review or publication workflow.")
async def get_tool_workspace() -> dict:
    return await _call("GET", "/tools")


@extended_tool(description=_("Rename your own analysis record without changing its original question or results. Use title_revision from get_run as base_revision. Supply a concise title in the user's language."))
async def rename_run(run_id: str, title: RunTitle, base_revision: int) -> dict:
    return _compact_run(await _call("PATCH", f"/runs/{run_id}/title", json={"title": title, "base_revision": base_revision}))

@extended_tool(description=_("Correct a completed Run conclusion using recorded step evidence. Preserve the earlier conclusion and record the correction reason. Use conclusion_revision from get_run as base_revision."))
async def review_run_conclusion(run_id: str, review: RunConclusionReview, ctx: Context | None = None) -> dict:
    body = review.model_dump(mode="json")
    body["author"] = _author(review.author, ctx)
    return _compact_run(await _call("POST", f"/runs/{run_id}/conclusion-reviews", json=body))

def main() -> None:
    from .stdio import run_stdio

    if env("DL_LOCAL_MCP_TOKEN_FILE"):
        run_stdio(INSTRUCTIONS)
    else:
        mcp.run("stdio")  # Tool discovery before a local Agent connection is set up.


if not RECIPES:
    for tool in ("get_recipe", "save_recipe", "preview_recipe", "archive_recipe"):
        mcp.remove_tool(tool)
    if EXTENDED:
        for tool in ("list_recipes", "use_recipe"):
            mcp.remove_tool(tool)


if __name__ == "__main__":
    main()
