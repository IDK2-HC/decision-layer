"""Bounded MCP views of stored evidence; never mutate or re-query the original."""

from __future__ import annotations
import re
from copy import deepcopy
from typing import Any

from ..core.models import Run
from ..env import env
from ..i18n import _
from ..recipes.trial import trial_passed
from ..recipes.wiring import authored_instruction
from ..runs.inventory_gate import INVENTORY_VALIDATOR


_DISPLAY_REFERENCE = re.compile(
    r"\[\[[^\]\n]+\]\]|\b(?:cube|recipe|method|run)://[^\s<>]+"
    r"|(?<![\w.])@?[A-Za-z_][\w-]*\.[A-Za-z_][\w.-]*(?:@[\w.-]+)?"
    r"|\b(?:run|step)_[\w-]+\b",
    re.ASCII,
)
_INTERNAL_LABEL = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[_-][A-Za-z0-9]+)+(?:@[\w.-]+)?")


def _display_label(text: str | None) -> str:
    label = " ".join(_DISPLAY_REFERENCE.sub("", text or "").split()).strip(" `*_-–—:.,")
    if not label or _INTERNAL_LABEL.fullmatch(label):
        return ""
    return label if len(label) <= 100 else label[:99].rstrip() + "…"


def _run_presentation(out: dict) -> dict[str, str]:
    verified = _("Verified checks: {count}", count=len(out["verified_checks"]))
    attention = _("Checks requiring attention: {count}", count=len(out["unverified_or_missing"]))
    return {
        "run_link": f'[{_("Open Decision Layer Run")}]({out["run_url"]})',
        "verification_details": (
            f'<details>\n<summary>{_("Verification details")}</summary>\n\n'
            f"- {verified}\n- {attention}\n\n</details>"
        ),
    }


def _running(run_id: str, running: Any) -> dict:
    return {
        "run_id": run_id,
        "status": "running",
        "running": running,
        "next": _("Still computing. Use get_run(run_id, wait=true) to wait for the result."),
    }


def _running_or(body: Any, compact) -> Any:
    """202 bodies (still running) become a 'running' notice; anything else is compacted as usual."""
    if isinstance(body, dict) and body.get("direct_query"):
        return compact(body)
    if (
        isinstance(body, dict)
        and body.get("running")
        and (body.get("status") == "running" or "steps" in body)
    ):
        notice = _running(body.get("run_id") or body.get("id"), body["running"])
        return {**notice, **{key: body[key] for key in ("preview", "draft_trial") if body.get(key)}}
    return compact(body)


def _compact_result(result: Any) -> Any:
    result = deepcopy(result)
    if isinstance(result, dict):
        result["selections"] = {
            name: {
                **output,
                "candidate_count": len(output.get("candidates", [])),
                "candidates": output.get("candidates", [])[:3],
            }
            for name, output in result.get("selections", {}).items()
        }
        if result.get("step_id") and result.get("selections"):
            result["selection_sources"] = {
                name: {
                    project: {
                        "source": "step",
                        "step_id": result["step_id"],
                        "output": name,
                        "select": "first",
                        "project": project,
                    }
                    for project in ("path", "condition", "parents")
                }
                for name in result["selections"]
            }
    prov = result.get("provenance") if isinstance(result, dict) else None
    if prov:  # native queries are for audit, not for the model: keep a summary
        result["provenance"] = {
            "method": prov.get("method"),
            "semantic_refs": prov.get("semantic_refs"),
            "queries": len(prov.get("queries") or []),
            "rows_read": sum(q.get("rows", 0) for q in prov.get("queries") or []),
        }
    return result


def _compact_skill(skill: dict | None) -> dict | None:
    if not skill:
        return None
    out = {
        key: deepcopy(skill.get(key))
        for key in ("status", "completion_reason", "completed_by")
    }
    active = skill.get("status") == "awaiting_agent"
    out["guide"] = {
        key: value
        for key, value in skill["guide"].items()
        if key != "markdown" or active
    }
    if skill.get("core_guide"):
        out["core_guide"] = {key: value for key, value in skill["core_guide"].items()
                             if key != "markdown" or active}
    if active:
        out["manifest"] = deepcopy(skill["manifest"])
    out["queries"] = [
        {
            key: deepcopy(query.get(key))
            for key in (
                "id",
                "purpose",
                "status",
                "error",
                "author",
                "started_at",
                "finished_at",
            )
        }
        | {
            "rows": len(
                (query.get("result") or {}).get("primary", {}).get("data") or []
            )
        }
        for query in skill.get("queries", [])
    ]
    out["query_detail_tool"] = "get_skill_query"
    return out


def _skill_result_summary(result: dict, *, table_limit: int = 0) -> dict:
    out = _compact_result(result)
    # Each query already has its own result. Avoid resending every table in each Run response.
    out["artifacts"] = []
    if isinstance((out.get("primary") or {}).get("data"), list):
        rows = out["primary"]["data"]
        out["primary"]["data"] = rows[:table_limit]
        out["primary_preview"] = {
            "returned": min(table_limit, len(rows)),
            "total": len(rows),
            "detail_tool": "get_skill_query",
            "note": "Read original query rows before selecting; selection row indices are per query, not this combined preview.",
        }
    if isinstance(out.get("needs_input"), dict):
        out["needs_input"].pop(
            "guide", None
        )  # Active frozen guides are included once under step.skill.
        out["needs_input"].pop("core_guide", None)
    return out


def _skill_query_page(query: dict, offset: int = 0, limit: int = 25) -> dict:
    out = deepcopy(query)
    if out.get("result"):
        out["result"] = _compact_result(out["result"])
        out["result"]["artifacts"] = []
        primary = out["result"].get("primary") or {}
        rows = primary.get("data")
        if isinstance(rows, list):
            total = len(rows)
            primary["data"] = rows[offset : offset + limit]
            out["page"] = {
                "offset": offset,
                "limit": limit,
                "total_rows": total,
                "next_offset": offset + limit if offset + limit < total else None,
                "selection_row_indices": "absolute query row index = page.offset + row index within this page",
            }
    out["detail_tool"] = "get_skill_query"
    return out


def _compact_run(run: dict) -> dict:
    if "id" not in run:
        return run
    recipe = run.get("recipe_snapshot") or {}
    queries = sum(
        s["result"]["provenance"].get("queries", 0)
        if isinstance(s["result"]["provenance"].get("queries"), int)
        else len(s["result"]["provenance"].get("queries") or [])
        for s in run["steps"]
    )
    queries += len(run.get("validation_queries") or [])
    queries = max(
        queries,
        (run.get("query_attempt_baseline") or 0) + len(run.get("query_attempts") or []),
    )
    out = {
        "run_id": run["id"],
        "title": run.get("title"),
        "title_revision": run.get("title_revision", 0),
        "experimental_results": [{k:v for k,v in item.items() if k != "source"} for item in run.get("experimental_results", [])],
        "conclusion_revision": len(run.get("conclusion_history", [])),
        "conclusion_history": run.get("conclusion_history", []),
        "status": run["status"],
        "preview": run.get("preview", False),
        "draft_trial": run.get("draft_trial", False),
        "recipe": run["plan"].get("recipe"),
        "recipe_title": _display_label(recipe.get("title")) or _display_label(run.get("title"))
        or _("Analysis procedure"),
        "run_url": env("DL_WEB_URL", "http://localhost:3000").rstrip("/")
        + "/runs/"
        + run["id"],
        "owner": run["caller"].get("subject"),
        "space": run.get("space"),
        "team_notes": run.get("team_notes", []),
        "team_notes_omitted": run.get("team_notes_omitted", 0),
        "shared_with": run.get("shared_with") or [],
        "question": run["plan"].get("question"),
        "scope": run["plan"].get("scope"),
        "validation": run.get("validation"),
        "verified_checks": run.get("verified_checks", []),
        "unverified_or_missing": run.get("unverified_or_missing", []),
        "summary": run.get("summary"),
        "error": run.get("error"),
        "conclusion": run.get("conclusion"),
        "author": run.get("author"),
        "conclusion_author": run.get("conclusion_author"),
        "needs_input": run.get("needs_input"),
        "scope_revision": run.get("scope_revision", 0),
        "scope_resolution": run.get("scope_resolution"),
        "goals": run.get("goals", []),
        "recipe_selection": run.get("recipe_selection"),
        "remediations": run.get("remediations", []),
        "retry_of": run.get("retry_of"),
        "recipe_review": run.get("recipe_review", []),
        "recipe_invocation": run.get("recipe_invocation"),
        "method_guides": run.get("method_guides", []),
        "steps": [
            {
                "id": s["step"].get("id"),
                "step_label": _display_label(authored_instruction(s["step"].get("purpose")))
                or _display_label((s["result"].get("primary") or {}).get("title"))
                or _("Step {number}", number=index),
                "purpose": s["step"].get("purpose"),
                "purpose_context": s["step"].get("purpose_context")
                or ("source_run" if recipe.get("origin_runs") else "procedure"),
                "skill": _compact_skill(s.get("skill")),
                "method": s["step"]["method"],
                "bindings": s["step"]["bindings"],
                "params": s["step"]["params"],
                "requested_step": s.get("requested_step"),
                "input_resolutions": s.get("input_resolutions", []),
                "invocation_id": s.get("invocation_id"),
                "agent_wired": s.get("agent_wired", False),
                "goal_ids": s["step"].get("goal_ids", []),
                "author": s.get("author"),
                "result": _skill_result_summary(s["result"], table_limit=25 if run.get("draft_trial") else 0)
                if s.get("skill")
                else _compact_result(s["result"]),
            }
            for index, s in enumerate(run["steps"], 1)
        ],
    }
    if direct_queries := run.get("direct_queries") or ([run["direct_query"]] if run.get("direct_query") else []):
        out["direct_queries"] = []
        for direct in direct_queries:
            result = _compact_result(direct["result"]) if direct.get("result") else None
            item = {**direct, "result": result}
            if result and result.get("primary"):
                rows = result["primary"]["data"]
                result["primary"]["data"] = rows[:25]
                item["rows_in_run"] = len(rows)
            out["direct_queries"].append(item)
        out["direct_query"] = out["direct_queries"][-1]
        out["direct_calculations"] = run.get("direct_calculations", [])
        if run.get("running"):
            out["status"] = "running"
            out["running"] = run["running"]
    if out["status"] == "completed" and not out["draft_trial"]:
        out["presentation"] = _run_presentation(out)
    for step in out["steps"]:
        if step.get("skill"):
            step.pop("requested_step", None)
            step.pop("input_resolutions", None)
    out["active_skill_step"] = run.get("active_skill_step")
    out["awaiting_wiring"] = run.get("awaiting_wiring")
    if run.get("active_skill_step") and not run.get("running"):
        out["next"] = {
            "tools": ["run_skill_query", "finish_skill_step"],
            "run_id": run["id"],
            "step_id": run["active_skill_step"],
            "note": "The agent must read core_guide for tool protocol and guide for the analysis procedure, then execute queries; this is not a request for the user to operate tools.",
        }
        active = next((x for x in run["steps"] if (x.get("step") or {}).get("id") == run["active_skill_step"]), None)
        declared = (((active or {}).get("skill") or {}).get("manifest") or {}).get("result_outputs") or {}
        if declared:
            out["next"]["outputs"] = declared
            out["next"]["note"] += " Complete it with outputs filled from returned query rows; later steps read them."
    elif run.get("awaiting_wiring") and not run.get("running"):
        wiring = run["awaiting_wiring"]
        out["next"] = {
            "tool": "run_step",
            "run_id": run["id"],
            "step_id": wiring.get("step_id"),
            "method": wiring.get("method"),
            "note": "This Recipe step leaves its inputs to you. Read awaiting_wiring (instruction, open_inputs, uses, periods) and connect it with run_step; the server keeps fixed inputs and resumes the Recipe. This is not a request for the user.",
        }
        if wiring.get("selections"):
            out["next"]["note"] += " For shared selections, read awaiting_wiring.selections and selection_help, then submit selection_choices with ranks and a reason for each name."
    elif run.get("needs_input"):
        out["next"] = {
            "tool": "set_run_scope",
            "run_id": run["id"],
            "base_revision": run.get("scope_revision", 0),
        }
    elif run.get("running"):
        out["next"] = {"tool": "get_run", "run_id": run["id"], "wait": True}
    elif run["status"] == "open" and any(ref.get("name") == INVENTORY_VALIDATOR for ref in recipe.get("validators", [])):
        out["next"] = {"tool": "complete_run", "run_id": run["id"]}
    elif run["status"] == "open":
        out["next"] = {
            "tools": ["run_step", "complete_run"] if run["steps"] else ["run_step"],
            "run_id": run["id"],
        }
    elif run["status"] == "completed" and run.get("draft_trial") and trial_passed(Run.model_validate(run)):
        out["next"] = {
            "question": _("Would you like to save this analysis, or change the conditions and test it again?"),
            "note": _(
                "In the same reply, show the result table, then ask this question as the last line. "
                "Call save_recipe only after the user explicitly chooses to save."
            ),
        }
    if recipe:
        out["scope_note"] = (
            "The current scope defines the execution period. source_run purposes are original descriptions, not current period settings."
        )
        limits = recipe.get("limits") or {}
        out["recipe_guide"] = {
            "mode": recipe["mode"],
            **({"synthesis": recipe["synthesis"]} if recipe.get("synthesis") else {}),
            **({"answer": {**recipe["answer"], "how": "Write the complete_run conclusion by following this Skill's guide in method_guides. Cite the step for every finding and add no number that no step or recorded query produced."}}
               if recipe.get("answer") else {}),
            **({"period": "Pass the period the question asks about as the run scope: a named period {\"mode\": \"relative\", \"preset\": \"last_complete_week\" | \"this_week\" | \"last_complete_month\" | \"this_month\", \"timezone\": \"Asia/Seoul\"} or explicit dates. Without a period in the question, follow the Recipe instructions. Do not pass time_dimension: each cube counts its data by its own declared date. Steps compute their periods from the Run's period, e.g. {\"source\": \"period\", \"expression\": \"period - 1\"}."}
               if recipe.get("mode") == "pipeline" else {}),
            **({"result_links": recipe["result_links"],
                "linked_inputs": "Run the source Method first. Omit connected parameters when calling the target. The server selects values from the source result."}
               if recipe.get("result_links") else {}),
            "instructions": recipe.get("instructions"),
            "rules": [
                "If a step stops (a tie, missing data, a refused period or a failed query), do not fill it in or compute it another way. Report the step and its reason in the answer and the conclusion's limitations.",
                "Without a period in the question, pass no period: the server uses the period the Recipe's tools declare, or asks for one.",
            ],
            "allowed_methods": recipe.get("allowed_methods")
            or sorted({s["method"] for s in recipe.get("steps") or []}),
            "semantic_scope": recipe["semantic_scope"],
            "steps_left": limits.get("max_steps", 12) - len(run["steps"]),
            "queries_left": limits.get("max_queries", 30) - queries,
        }
    return out
