"""Dependency-scoped Cube change detection for compiled Recipe plans."""

from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
from typing import Any

from ..core.errors import DecisionLayerError
from ..core.models import CompiledRecipePlan, Recipe, SemanticCatalog
from ..recipes.wiring import short


class RecipeDrift(DecisionLayerError):
    code = "RECIPE_DRIFT"
    http_status = 409


def digest(value: Any) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def visible_signatures(catalog: SemanticCatalog, refs: set[str]) -> dict[str, str]:
    result = {}
    for item in catalog.objects:
        if item.ref not in refs or not item.public:
            continue
        # Visibility of other fields can vary per caller. Compare relationships
        # between the fields this Recipe actually depends on.
        chosen_dimensions = sorted(set(item.dimension_refs) & refs)
        result[item.ref] = digest({
            "kind": item.kind,
            "data_type": item.data_type,
            "metric_kind": item.metric_kind,
            "entity": item.entity,
            "dimensions": chosen_dimensions,
            "time": item.time_dimension if item.time_dimension in refs else None,
            "ratio_parts": list(item.ratio_parts or ()),
            "unit": item.metadata.get("unit"),
            "format": item.metadata.get("format"),
        })
    return result


def model_manifest() -> dict | None:
    """The trusted Cube deployment writes this file atomically when it promotes a model."""
    path = os.environ.get("DL_CUBE_MODEL_MANIFEST")
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data["revision"], str) or not isinstance(data["members"], dict):
            raise ValueError("invalid manifest shape")
        if not all(isinstance(key, str) and isinstance(value, str) for key, value in data["members"].items()):
            raise ValueError("invalid member signatures")
        return data
    except (OSError, KeyError, ValueError, TypeError):
        raise RecipeDrift(
            "The active Cube model revision could not be verified. Check the deployment's model manifest."
        ) from None


def model_signatures(refs: set[str], manifest: dict | None) -> dict[str, str] | None:
    if manifest is None:
        return None
    result = {}
    for ref in sorted(refs):
        signature = _member_signature(ref, manifest["members"])
        if signature is not None:
            result[ref] = signature
    missing = refs - set(result)
    if missing:
        raise RecipeDrift("The Cube deployment cannot verify all model dependencies of this Recipe.",
                          members=sorted(missing))
    return result


def _member_signature(ref: str, members: dict[str, str]) -> str | None:
    candidate = short(ref)
    if not candidate:
        return None
    return members.get(ref) or members.get(candidate) or members.get(candidate.split(".")[0])


def check_catalog(recipe: Recipe, catalog: SemanticCatalog) -> None:
    if recipe.authoring != "natural":
        return
    plan = recipe.compiled_plan
    if plan is None:
        raise RecipeDrift("Compile and validate this Recipe version before using it.")
    refs = set(plan.semantic_members)
    current = visible_signatures(catalog, refs)
    missing = refs - set(current)
    if missing:
        # Deliberately do not distinguish private members from removed members.
        raise RecipeDrift("Some fields are currently unavailable for this Recipe. Review the current permissions and model.",
                          members=sorted(missing))
    changed = sorted(ref for ref, previous in plan.semantic_members.items() if current[ref] != previous)
    if changed:
        raise RecipeDrift("The Cube fields used by this Recipe have changed. Save the Recipe again against the current Cube catalog.",
                          members=changed)
    check_model(recipe, model_manifest())


def check_model(recipe: Recipe, manifest: dict | None) -> None:
    plan = recipe.compiled_plan
    if not plan or plan.model_members is None:
        return
    current = model_signatures(set(plan.model_members), manifest)
    if current is None:
        raise RecipeDrift("The Cube model revision is unavailable. Recheck the deployment before running this Recipe.")
    changed = sorted(ref for ref, previous in plan.model_members.items() if current[ref] != previous)
    if changed:
        raise RecipeDrift("The Cube model used by this Recipe changed. Save the Recipe again against the current Cube catalog.",
                          members=changed)


def impact(recipes: list[Recipe], candidate: dict) -> list[dict[str, Any]]:
    return impact_for_plans([(recipe.name, recipe.version, recipe.compiled_plan)
                             for recipe in recipes if recipe.compiled_plan], candidate)


def impact_for_plans(plans: list[tuple[str, str, CompiledRecipePlan]], candidate: dict) -> list[dict[str, Any]]:
    """Read-only promotion check. Report only plans that need attention."""
    report = []
    for name, version, plan in plans:
        if plan.model_members is None:
            report.append({"recipe": name, "version": version, "state": "unverified"})
            continue
        candidate_members = candidate["members"]
        changed = sorted(
            ref for ref, previous in plan.model_members.items()
            if _member_signature(ref, candidate_members) != previous
        )
        if changed:
            report.append({"recipe": name, "version": version, "state": "review", "members": changed})
    return report
