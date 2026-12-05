"""Prepare a Cube model release manifest and report active Recipe impact.

The operator runs this against the exact model artifact intended for the Cube
deployment. Replace the runtime manifest atomically as part of that promotion;
reading /meta alone cannot detect same-shape formula or join changes.
"""

from __future__ import annotations

import argparse
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile

import yaml

from ..core.models import CompiledRecipePlan
from .drift import digest, impact_for_plans

COSMETIC_FIELDS = {"title", "description", "shortTitle"}
MODEL_FILES = {".yaml", ".yml", ".js", ".mjs", ".py", ".jinja", ".jinja2", ".j2", ".sql"}


def _without_labels(value):
    if isinstance(value, dict):
        return {key: _without_labels(item) for key, item in value.items() if key not in COSMETIC_FIELDS}
    if isinstance(value, list):
        return [_without_labels(item) for item in value]
    if isinstance(value, date):
        return value.isoformat()
    return value


def build_model_manifest(model_root: Path, *, configuration: list[Path] | None = None) -> dict:
    """Fingerprint Cube files and conservative transitive dependencies.

    Recognized declarative cubes and views have per-model signatures. Dynamic
    files/config invalidate every covered model, because static lineage may not
    reveal what their code affects.
    """
    root = model_root.resolve(strict=True)
    definitions, artifacts, opaque = {}, {}, {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if (any(part.startswith(".") for part in relative.parts) or not path.is_file()
                or path.suffix.lower() not in MODEL_FILES):
            continue
        if not path.resolve().is_relative_to(root):
            raise ValueError("Cube model symlinks must stay inside the release artifact")
        rel = relative.as_posix()
        raw = path.read_bytes()
        artifacts[rel] = sha256(raw).hexdigest()
        if path.suffix.lower() not in {".yaml", ".yml"}:
            opaque[rel] = artifacts[rel]
            continue
        for document in yaml.safe_load_all(raw):
            if not isinstance(document, dict) or set(document) - {"cubes", "views"}:
                # Roots such as templates/config may change any model.
                opaque[rel] = artifacts[rel]
                continue
            for category in ("cubes", "views"):
                for model in document.get(category) or []:
                    name = model.get("name")
                    if not isinstance(name, str) or name in definitions:
                        raise ValueError("Cube release requires distinct named models")
                    definitions[name] = _without_labels(model)
    if not definitions:
        raise ValueError("A Cube release must contain declarative cubes or views to verify")
    for index, path in enumerate(configuration or []):
        key = f"config:{index}:{path.name}"
        artifacts[key] = sha256(path.read_bytes()).hexdigest()
        opaque[key] = artifacts[key]

    tokens = {name: re.compile(r"(?<![\w])" + re.escape(name) + r"(?![\w])") for name in definitions}
    dependencies = {
        name: set(other for other, pattern in tokens.items() if other != name and pattern.search(json.dumps(spec, ensure_ascii=False)))
        for name, spec in definitions.items()
    }
    members = {}
    for name in sorted(definitions):
        pending, closure = [name], set()
        while pending:
            current = pending.pop()
            if current not in closure:
                closure.add(current)
                pending.extend(dependencies[current] - closure)
        members[name] = digest({"models": {ref: definitions[ref] for ref in sorted(closure)}, "dynamic": opaque})
    return {"revision": digest(artifacts), "members": members}


def active_plans(recipes_dir: Path) -> list[tuple[str, str, CompiledRecipePlan]]:
    if not recipes_dir.is_dir():
        raise ValueError("The active Recipe store must be an existing directory")
    versions = {}
    for path in sorted(recipes_dir.rglob("*.y*ml")):
        if not path.is_file() or any(part.startswith(".") for part in path.relative_to(recipes_dir).parts):
            continue
        candidate = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(candidate, dict) or candidate.get("status", "published") != "published":
            continue
        name, version = candidate.get("name"), candidate.get("version")
        if not isinstance(name, str) or not isinstance(version, str) or (recipes_dir / ".retired" / f"{name}.json").exists():
            continue
        key = tuple(int(part) for part in version.split("."))
        if name not in versions or key > versions[name][0]:
            versions[name] = (key, version, candidate.get("compiled_plan"))
    return [(name, value[1], CompiledRecipePlan.model_validate(value[2]))
            for name, value in sorted(versions.items()) if value[2]]


def write_manifest(data: dict, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(data, handle, ensure_ascii=False, sort_keys=True, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            os.chmod(temp, 0o644)
            os.replace(temp, output)
        finally:
            temp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    parser.add_argument("--config", action="append", type=Path, default=[],
                        help="Include a runtime Cube config or other dynamic model input in the revision.")
    parser.add_argument("--recipes", type=Path, help="Check published Recipe fingerprints before a promotion.")
    parser.add_argument("--require-recipe", action="append", default=[], metavar="NAME@VERSION",
                        help="Require this exact published, compiled Recipe to be in the checked store.")
    parser.add_argument("--expected-manifest", type=Path,
                        help="Require the verified model artifact to match an installed manifest in full.")
    parser.add_argument("--output", type=Path, help="Write the candidate release manifest only when the check passes.")
    args = parser.parse_args()
    if args.require_recipe and not args.recipes:
        parser.error("--require-recipe needs --recipes")
    manifest = build_model_manifest(args.model_dir, configuration=args.config)
    plans = active_plans(args.recipes) if args.recipes else []
    checked = [f"{name}@{version}" for name, version, _ in plans]
    affected = impact_for_plans(plans, manifest)
    report = {"revision": manifest["revision"], "checked_recipe_count": len(checked), "affected": affected}
    missing = sorted(set(args.require_recipe) - set(checked))
    if missing:
        report["missing_required_recipes"] = missing
    if args.expected_manifest:
        installed = json.loads(args.expected_manifest.read_text(encoding="utf-8"))
        report["matches_expected_manifest"] = manifest == installed
    print(json.dumps(report, ensure_ascii=False))
    if missing or report.get("matches_expected_manifest") is False:
        return 3
    if affected:
        return 2
    if args.output:
        write_manifest(manifest, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
