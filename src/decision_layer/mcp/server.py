"""Decision Layer tools dispatch through the authenticated MCP transport."""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import re
import time
from typing import Any, Literal
from urllib.parse import quote

import httpx
from pydantic import Field, ValidationError, model_validator
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from starlette.types import ASGIApp

from ..core.ids import SemanticRefStr
from ..core.models import (
    AgentSelectionChoice,
    AnalysisGoal,
    ExecutionAuthor,
    Filter,
    Recipe,
    RecipeReview,
    RecipeSelection,
    RunConclusion,
)
from ..core.titles import RunTitle
from ..core.periods import PeriodChoice
from ..methods.assets import MethodWriteRequest
from ..recipes.authoring_check import AuthoringCheck, compact_flow
from ..recipes.drift import CatalogReview
from ..service import DirectCubeSpec, RecipeTrialEvidence, ScopeIn
from ..core.models import DirectCalculationRequest

from .presentation import (
    _running_or,
    _compact_result,
    _compact_skill,
    _skill_result_summary,
    _skill_query_page,
    _compact_run,
)

from ..env import env
from ..i18n import _, configured_locale, get_locale, reset_locale, set_locale, using_locale

LOCALE = configured_locale()
_registration_locale = set_locale(LOCALE)

from .instructions import DOCS, SECTIONS

# Deployment / experiment knobs (ADR-032):
#   DL_MCP_METHODS   comma list of Methods to expose (default: all)
#   DL_MCP_RECIPES   "off" disables Recipe execution and authoring
#   DL_MCP_RULES     "relaxed" (default, ADR-032): simple arithmetic allowed, judgements only from results;
#                           "strict": numbers only as returned
METHODS = {m.strip() for m in env("DL_MCP_METHODS", "").split(",") if m.strip()}
RECIPES = env("DL_MCP_RECIPES", "on").lower() != "off"
RULES = env("DL_MCP_RULES", "relaxed").lower()


def allowed(method: str) -> bool:
    return not METHODS or method in METHODS


def instructions() -> str:
    with using_locale(LOCALE):
        return _instructions()


def _instructions() -> str:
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
        *([_(SECTIONS["direct_query"])] if not METHODS else []),
        _("Write user-facing purposes, findings and conclusions in {language} unless the user requests another language. Keep semantic identifiers, queries and source code unchanged.",
          language=_("Korean") if LOCALE == "ko" else _("English")),
        _(
            "For Method or Recipe execution, start one Run with the original question. Execute every Method with run_step on that run_id, supplying a purpose. Finish with complete_run and evidence-linked findings. Even a single Method execution needs a Run. During authoring, confirm the scope and get the required approvals before sample QA."
        ),
        *(
            [_(SECTIONS["proceed"]), _(SECTIONS["routing"]), _(SECTIONS["reuse"])]
            + [_(SECTIONS["recipe_discovery_fallback"])]
            if RECIPES
            else []
        ),
        _(SECTIONS["authoring_preflight"]),
        _(SECTIONS["record_question"]),
        _(SECTIONS["analysis_limits"]),
        _(SECTIONS["authoring_choice"]),
        _(SECTIONS["authoring_cube_gate"]),
        *([_(SECTIONS["recipe_authoring_approval"]), _(SECTIONS["recipe_authoring_qa"])] if RECIPES else []),
        _(SECTIONS["conclude"]),
        _(SECTIONS["run_presentation"]),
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


async def _authoring_catalog_error(refs: list[SemanticRefStr] | None) -> dict | None:
    if not refs:
        return None
    catalog = await _call("GET", "/semantic/catalog")
    if "error" in catalog:
        return catalog
    available = {item["ref"] for item in catalog["objects"]}
    missing = sorted(set(refs) - available)
    if missing:
        return {"error": {"code": "AUTHORING_CUBE_FIELDS_MISSING", "details": {"missing_refs": missing},
                          "message": _("Required fields are missing from your Cube catalog. Stop authoring and request the Cube definitions.")}}
    return None


@mcp.tool(description=_(DOCS["save_method"]))
async def save_method(name: str, method: MethodWriteRequest, required_semantic_refs: list[SemanticRefStr] | None = None) -> dict:
    if not allowed(name):
        return _not_exposed(name)
    if error := await _authoring_catalog_error(required_semantic_refs):
        return error
    return await _call("PUT", f"/methods/{quote(name, safe='')}/source",
                       json=method.model_dump(mode="json", exclude_unset=True))


@mcp.tool(description=_(DOCS["archive_method"]))
async def archive_method(name: str, base_version: str) -> dict:
    if not allowed(name):
        return _not_exposed(name)
    return await _call("DELETE", f"/methods/{quote(name, safe='')}", params={"base_version": base_version})


def _recipe_disabled() -> dict:
    return {"error": {"code": "RECIPE_NOT_EXPOSED", "message": "Recipes are not available in this MCP profile."}}


def _recipe_method_error(recipe: dict, *, include_guides: bool = False) -> dict | None:
    names = [step["method"] for step in recipe.get("steps", [])] + recipe.get("allowed_methods", [])
    if include_guides:
        names.extend(guide["name"] for guide in recipe.get("guides", []))
    if recipe.get("answer"):
        names.append(recipe["answer"]["method"])
    return next((_not_exposed(name) for name in names if not allowed(name)), None)


def _review_source_text(body: dict) -> str:
    def block(filename: str, value: str) -> str:
        fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", value)), default=0))
        return f"**{filename}**\n\n{fence}\n{value}{'' if value.endswith(chr(10)) else chr(10)}{fence}"

    files = []
    if document := body.get("recipe_source"):
        files.append(block("recipe.json", json.dumps(document, ensure_ascii=False, indent=2)))
    requested = body.get("method_source", {})
    if source := requested.get("content"):
        files.append(block(_("Requested procedure source"), source))
    if guide := requested.get("skill_markdown"):
        files.append(block("SKILL.md", guide))
    for item in body.get("method_sources", []):
        method = item["method"]
        files.append(block("SKILL.md" if method["implementation"] == "skill" else "method.py", method["content"]))
        if guide := method.get("skill_markdown"):
            files.append(block("SKILL.md", guide))
    return "\n\n".join(files) if files else _("The requested file is unavailable in this review copy.")


@mcp.tool(description=_(DOCS["check_authoring"]), annotations=ToolAnnotations(readOnlyHint=True))
async def check_authoring(proposal: dict[str, Any]) -> CallToolResult:
    """Accept a compact read-only sketch or the exact publication proposal."""
    try:
        if proposal.get("phase", "flow") in ("flow", "review"):
            permissions = await _call("GET", "/me/permissions")
            roles = permissions.get("caller", {}).get("space_roles", {})
            managed = {space for space, role in roles.items() if role == "manager"}
            proposal = compact_flow(proposal, managed)
        proposal = AuthoringCheck.model_validate(proposal)
    except (ValueError, TypeError) as error:
        allowed_fields = {"recipe", "methods", "name", "title", "steps", "method", "phase", "scope",
                          "space", "space_id", "version", "mode", "description", "bindings", "purpose", "params"}
        fields = (sorted({str(part) for item in error.errors(include_input=False, include_context=False)
                          for part in item["loc"] if part in allowed_fields})
                  if isinstance(error, ValidationError) else ["space"])
        title = _("Needs confirmation · The proposed steps are incomplete.")
        question = _("Which steps should the analysis include?")
        headers = " | ".join((_("Stage"), _("Receives"), _("Work"), _("Keeps")))
        markdown = f"1. {title}\n\n| {headers} |\n| --- | --- | --- | --- |\n| — | — | — | — |\n\n{question}"
        return CallToolResult(content=[TextContent(type="text", text=markdown)],
                              structuredContent={"status": "needs_input", "question": question,
                                                 "diagnostics": [{"code": "AUTHORING_INPUT_INVALID", "fields": fields}]})

    names = [item.name for item in proposal.methods]
    if proposal.recipe:
        recipe = proposal.recipe.model_dump(mode="json")
        names.extend([step["method"] for step in recipe["steps"]])
        names.extend(recipe["allowed_methods"])
        names.extend(recipe["method_parameters"])
        names.extend(guide["name"] for guide in recipe["guides"])
        if recipe["answer"]:
            names.append(recipe["answer"]["method"])
    if (proposal.recipe and not RECIPES) or any(not allowed(name) for name in names):
        body = {"status": "blocked"}
    else:
        # Method dependencies and a stored revision also need the active profile.
        profile = {"X-Decision-Layer-Method-Profile": ",".join(sorted(METHODS))} if METHODS else {}
        body = await _call("POST", "/authoring:check", json=proposal.model_dump(mode="json", exclude_unset=True),
                           headers=profile)
    if not isinstance(body, dict) or not (markdown := body.pop("markdown", None)):
        markdown = _("The review is unavailable. Can you confirm the team and your authoring access?")
        return CallToolResult(content=[TextContent(type="text", text=markdown)],
                              structuredContent={"status": "blocked"}, isError=True)
    if body.get("status") == "valid":
        locale = body.pop("locale", get_locale())
        if proposal.source:
            markdown = _review_source_text(body)
            body.pop("question", None)
            body["presentation"] = {"locale": locale, "format": "requested_source"}
        else:
            body["presentation"] = {"locale": locale,
                                    "format": "mermaid" if markdown.startswith("```mermaid\n") else "text",
                                    "final_answer": "verbatim"}
    return CallToolResult(content=[TextContent(type="text", text=markdown)], structuredContent=body)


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
async def save_recipe(recipe: Recipe, base_version: str | None = None, note: str | None = None,
                      required_semantic_refs: list[SemanticRefStr] | None = None,
                      trial: RecipeTrialEvidence | None = None,
                      expected_plan_fingerprint: str | None = None, catalog_review: CatalogReview | None = None) -> dict:
    if not RECIPES:
        return _recipe_disabled()
    document = recipe.model_dump(mode="json")
    if error := _recipe_method_error(document, include_guides=trial is not None):
        return error
    if error := await _authoring_catalog_error(required_semantic_refs):
        return error
    return await _call("PUT", f"/recipes/{quote(recipe.name, safe='')}", json={
        "recipe": document, "base_version": base_version, "note": note,
        **({"trial": trial.model_dump(mode="json")} if trial else {}),
        **({"expected_plan_fingerprint": expected_plan_fingerprint} if expected_plan_fingerprint is not None else {}),
        **({"catalog_review": catalog_review.model_dump(mode="json")} if catalog_review else {}),
    })


@mcp.tool(description=_(DOCS["preview_recipe"]))
async def preview_recipe(name: str | None = None, version: str | None = None,
                         scope: ScopeIn | None = None, *, draft: Recipe | None = None) -> dict:
    if not RECIPES:
        return _recipe_disabled()
    if draft is None:
        if not name or not version:
            return {"error": _("Supply either a saved Recipe name and exact version, or a draft Recipe.")}
        if scope is None or scope.date_range is None:
            return {"error": _("Specify the dates for the full Recipe preview.")}
        recipe = await get_recipe(name, version)
        if "error" in recipe:
            return recipe
        if recipe.get("version") != version:
            return {"error": _("The saved Recipe does not match the requested version.")}
    else:
        if name is not None or version is not None:
            return {"error": _("Supply either a saved Recipe name and exact version, or a draft Recipe.")}
        if scope is None or scope.confirmed_dates() is None:
            return {"error": _("Confirm an explicit date range before testing the draft Recipe.")}
        if draft.mode != "pipeline":
            return {"error": _("Only a pipeline with steps can be previewed.")}
        candidate = draft.model_copy(update={"status": "draft", "authoring": "natural", "compiled_plan": None})
        document = candidate.model_dump(mode="json")
        if error := _recipe_method_error(document, include_guides=True):
            return error
        compiled = await _call("POST", "/recipes:compile", json={"recipe": document})
        if compiled.get("status") != "valid" or "error" in compiled:
            return compiled
        recipe = compiled.get("recipe") or {}
        if error := _recipe_method_error(recipe, include_guides=True):
            return error
    if recipe.get("mode") != "pipeline" or not recipe.get("steps"):
        return {"error": _("Only a pipeline with steps can be previewed.")}
    body = {
        "recipe": Recipe.model_validate(recipe).model_dump(mode="json"),
        "step_index": len(recipe["steps"]) - 1,
        "scope": scope.as_dict() if draft is not None else scope.model_dump(mode="json"),
        **({"draft_trial": True} if draft is not None else {}),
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


@mcp.tool(description=_(DOCS["start_analysis"]))
async def start_analysis(
    question: str,
    date_range: list[str] | None = None,
    time_dimension: str | None = None,
    filters: list[Filter] | None = None,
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
            "filters": [item.model_dump(mode="json") for item in (filters or [])],
            "inputs": inputs or {},
            "period": period.model_dump(mode="json") if period else None,
        },
    }
    return _running_or(await _call("POST", "/runs", json=body, params={"wait": WAIT_SECONDS}), _compact_run)


@mcp.tool(
    description=_(DOCS["query_cube"]),
    annotations=ToolAnnotations(destructiveHint=False),
)
async def query_cube(
    spec: DirectCubeSpec,
    question: str | None = None,
    title: RunTitle | None = None,
    space: str | None = None,
    author: ExecutionAuthor | None = None,
    run_id: str | None = None,
    ctx: Context = None,
) -> dict:
    return _compact_run(
        await _call(
            "POST", "/runs:query-cube", params={"wait": WAIT_SECONDS},
            json={
                "question": question, "title": title, "space": space, "run_id": run_id,
                "author": _author(author, ctx), "spec": spec.model_dump(mode="json"),
            },
        )
    )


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
            if compact.get("draft_trial"):
                out["trial_run"] = compact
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
    calculations: list[DirectCalculationRequest] | None = None,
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
                "calculations": [request.model_dump(mode="json") for request in calculations] if calculations else None,
            },
        )
    )


@mcp.tool(description=_(DOCS["get_run"]))
async def get_run(run_id: str, wait: bool = False) -> dict:
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        run = await _call("GET", f"/runs/{quote(run_id, safe='')}")
        if not wait or "id" not in run:
            return _compact_run(run)
        if not run.get("running"):
            if run.get("error") and not run.get("draft_trial") and not run.get("direct_query"):
                return {
                    "run_id": run_id, "status": "failed", "error": run["error"],
                    "verified_checks": run.get("verified_checks", []),
                    "unverified_or_missing": run.get("unverified_or_missing", []),
                }
            return _compact_run(run)
        if time.monotonic() >= deadline:
            return _running_or(run, _compact_run)
        await asyncio.sleep(2)


@mcp.tool(description="Show the signed-in account's DL spaces, roles and groups sent to Cube. In shared deployments, use this before choosing a space for authoring or execution. This does not expose other users or impersonate accounts.")
async def get_my_permissions() -> dict:
    return await _call("GET", "/me/permissions")


def main() -> None:
    from .stdio import run_stdio

    if env("DL_LOCAL_MCP_TOKEN_FILE"):
        run_stdio(INSTRUCTIONS)
    else:
        with using_locale(LOCALE):
            mcp.run("stdio")  # Tool discovery before a local Agent connection is set up.


if METHODS:
    mcp.remove_tool("query_cube")

if not RECIPES:
    for tool in ("get_recipe", "save_recipe", "preview_recipe", "archive_recipe"):
        mcp.remove_tool(tool)


reset_locale(_registration_locale)

if __name__ == "__main__":
    main()
