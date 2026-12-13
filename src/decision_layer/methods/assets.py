"""Versioned Method source and compatibility with managed drafts."""
from copy import copy
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import threading
from uuid import uuid4
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from ..core.errors import DecisionLayerError
from ..core.models import DataInput
from ..i18n import _
from ..recipes.drift import CatalogReview
from .skills import SkillMethod, python_skill_guide, revised_python_skill


class AssetError(DecisionLayerError):
    code = 'METHOD_ASSET_ERROR'
    http_status = 400


class AssetConflict(AssetError):
    code = 'METHOD_ASSET_CONFLICT'
    http_status = 409


class DraftRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    base_version: str | None = None  # None only for a Method created in the Web and never published
    revision: str | None = None
    version: str = Field(pattern=r'^\d+\.\d+\.\d+$')
    content: str = Field(min_length=1, max_length=150_000)
    skill_markdown: str | None = Field(default=None, min_length=1, max_length=100_000)
    authoring: Literal['plain'] | None = None
    data_inputs: dict[str, DataInput] | None = Field(default=None, max_length=12)


class RevisionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: str
    reviewed: bool = False
    note: str | None = Field(default=None, max_length=500)  # why this version changed


class CreateRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    implementation: str = Field(pattern=r'^(skill|python)$')
    name: str = Field(pattern=r'^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$', max_length=80)
    label: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300)
    space: str | None = None
    content: str | None = Field(default=None, min_length=1, max_length=150_000)
    skill_markdown: str | None = Field(default=None, min_length=1, max_length=100_000)
    authoring: Literal['plain'] | None = None
    data_inputs: dict[str, DataInput] | None = Field(default=None, max_length=12)


class MethodWriteRequest(DraftRequest):
    implementation: Literal["skill", "python"]
    space: str | None = None
    label: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, min_length=1, max_length=300)
    reviewed: bool = False
    note: str | None = Field(default=None, max_length=500)
    catalog_review: CatalogReview | None = None
    expected_definition_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


def _bundle_fields(implementation: str, skill_markdown: str | None) -> dict:
    if skill_markdown is None:
        return {}
    if implementation != "python":
        raise AssetError("Supply a standalone Skill in content and a Python Method guide in skill_markdown")
    if len(skill_markdown.encode()) > 100_000:
        raise AssetError("Bundled SKILL.md exceeds the 100 KB limit")
    return {"skill_markdown": skill_markdown}


def _declared_inputs(plain: bool, data_inputs: dict[str, DataInput] | None) -> dict:
    if data_inputs is None:
        return {}
    if not plain or not data_inputs:
        raise AssetError("Declare at least one input table for a plain Python Method.")
    return {"data_inputs": {name: spec.model_dump(mode="json") for name, spec in data_inputs.items()}}


def inspect_source(value, *, base=None, signature=None):
    """Build a Method from source and declarations without importing Python code."""
    if value["implementation"] == "skill":
        method = SkillMethod(value["content"])
        if (method.manifest.name, method.manifest.version) != (value["name"], value["version"]):
            raise ValueError("Skill name/version must match the publication fields")
    elif value.get("authoring") == "plain":
        from .plain import PlainPythonMethod, register_source

        guide = value.get("skill_markdown")
        if not guide:
            raise ValueError("A Python Method requires its SKILL.md guide.")
        python_skill_guide(guide, value["name"], value["version"])
        raw = value.get("data_inputs")
        inputs = {name: DataInput.model_validate(spec) for name, spec in raw.items()} if raw else None
        registration = register_source(value["content"], guide, signature=signature, base=base, data_inputs=inputs)
        method = PlainPythonMethod(value["content"], guide, registration, origin="managed")
    else:
        raise ValueError("Migrate this Python Method to SKILL.md and analyze before checking it.")
    method.manifest.space = value.get("space")
    return method


def suggested_methods(method):
    return [name for name in method.guide.suggested_methods
            if method.manifest.implementation != "python" or name != method.manifest.name]


class MethodAssets:
    def __init__(self, root, registry, *, activate_publications=True):
        self.root = Path(root).resolve() if root else None
        self.registry = registry
        self.lock = threading.RLock()
        self.retired = {}
        self.published_drafts = set()
        if self.root:
            self.root.mkdir(parents=True, exist_ok=True)
            retired_path = self.root / "retired.json"
            if retired_path.is_file():
                retired = json.loads(retired_path.read_text())
                if not isinstance(retired, dict) or any(
                    not isinstance(target, str) or not target or target == name
                    for name, target in retired.items()
                ):
                    raise AssetError("Invalid Method retirement map")
                self.retired = retired
            history = self.history()
            for entry in sorted(history, key=lambda item: tuple(map(int, item["version"].split(".")))):
                self._remember_published_draft(entry)
                if entry["implementation"] == "python" and entry.get("authoring") != "plain":
                    logging.getLogger(__name__).warning(
                        "Managed Method %s v%s needs migration to SKILL.md and analyze before execution.",
                        entry["name"], entry["version"],
                    )
                    continue
                method = self.load(entry)
                current = self.registry._methods.get(method.manifest.name)
                if current and current.manifest.version == method.manifest.version:
                    raise AssetConflict('Installed and UI assets share a version. Review the source ownership and publish a distinct version before startup.')
                activate = activate_publications and (current is None or tuple(map(int,method.manifest.version.split('.'))) >= tuple(map(int,current.manifest.version.split('.'))))
                self.registry.register(method, activate=activate)
            registered = {name for name, _ in self.registry._versions} | {entry["name"] for entry in history}
            if (set(self.retired) | set(self.retired.values())) - registered:
                raise AssetError("Method retirement requires installed Methods and replacements")
            archive_path = self.root / "archived.json"
            if archive_path.exists():
                archived = json.loads(archive_path.read_text())
                managed = {entry["name"] for entry in history}
                if not isinstance(archived, dict) or not archived.keys() <= managed:
                    raise AssetError("Invalid managed Method archive")
                for name in archived:
                    self.registry.archive(name)
            for name, replacement in self.retired.items():
                active = self.registry._methods.get(name)
                if active:
                    retired = copy(active)
                    retired.manifest = active.manifest.model_copy(update={"retired_by": replacement})
                    self.registry._methods[name] = retired
                    self.registry._versions[(name, active.manifest.version)] = retired

    def _write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')
        os.replace(temp, path)

    def _path(self, name):
        if not self.root:
            raise AssetError('Method editing storage is not configured')
        if not re.fullmatch(r'[a-z][a-z0-9_.-]*', name):
            raise AssetError('Invalid Method name')
        return self.root / 'drafts' / (name + '.json')

    def history(self, name=None):
        path = self.root / 'published.json' if self.root else None
        values = json.loads(path.read_text()) if path and path.exists() else []
        return [v for v in values if name is None or v['name'] == name]

    def _legacy_publication(self, name):
        candidates = [entry for entry in self.history(name)
                      if entry["implementation"] == "python" and entry.get("authoring") != "plain"]
        return max(candidates, key=lambda entry: tuple(map(int, entry["version"].split("."))), default=None)

    def drafts(self):
        directory = self.root / 'drafts' if self.root else None
        return [value for path in sorted(directory.glob("*.json"))
                if (value := self.draft(path.stem))] if directory and directory.exists() else []

    def _remember_published_draft(self, entry):
        if revision := entry.get("supersedes") or entry.get("revision"):
            self.published_drafts.add((entry["name"], revision))

    def create(self, req, actor):
        from .templates import starting_file
        with self.lock:
            previous = self.draft(req.name)
            plain = req.implementation == 'python'
            content = req.content
            guide = req.skill_markdown
            if plain:
                from .templates import plain_guide, plain_python
                content = content or plain_python()
                guide = guide or plain_guide(req.name, req.label, req.description)
            if content is None:
                content = starting_file(req.implementation, req.name, req.label, req.description)
            if len(content.encode()) > 150_000:
                raise AssetError('Source exceeds the 150 KB limit')
            bundle = _bundle_fields(req.implementation, guide)
            tables = _declared_inputs(plain, req.data_inputs)
            if req.name not in self.registry._methods and previous and all(
                previous.get(key) == value for key, value in {
                    'actor': actor, 'content': content, 'implementation': req.implementation,
                    'space': req.space, 'label': req.label, 'description': req.description,
                    'skill_markdown': guide, 'authoring': 'plain' if plain else None,
                    'data_inputs': tables.get('data_inputs'),
                }.items()
            ):
                return previous
            if (req.name in self.registry._methods or self.registry.is_archived(req.name) or previous
                    or self._legacy_publication(req.name)):
                raise AssetConflict(_('A Method with this name already exists.'))
            value = {'name':req.name,'base_version':None,'version':'0.1.0',
                'content':content, **bundle, **tables,
                'implementation':req.implementation,'revision':uuid4().hex,'actor':actor,'space':req.space,
                'label':req.label,'description':req.description,
                'updated_at':datetime.now(timezone.utc).isoformat(),'validation':None}
            if plain:
                value['authoring'] = 'plain'
            self._write(self._path(req.name), value)
            return value

    def discard(self, name, revision):
        with self.lock:
            value = self.draft(name)
            if value is None or value['revision'] != revision:
                raise AssetConflict(_('The draft changed. Reload it before deleting.'))
            self._path(name).unlink()

    def space_of(self, name):
        current = self.registry._methods.get(name)
        if current is not None:
            return current.manifest.space
        value = self.draft(name)
        if value is None:
            raise AssetError(_('Unknown Method draft'))
        return value.get('space')

    def draft(self, name):
        path = self._path(name)
        value = json.loads(path.read_text()) if path.exists() else None
        if value and not value.get("published") and (name, value["revision"]) not in self.published_drafts:
            return value
        return None

    def save(self, name, req, actor):
        with self.lock:
            if len(req.content.encode()) > 150_000:
                raise AssetError('Source exceeds the 150 KB limit')
            installed = self.registry._methods.get(name)
            current = installed.manifest if installed else None
            previous = self.draft(name)
            if self.registry.is_archived(name):
                raise AssetConflict("This Method is archived.")
            if current is None and (previous is None or previous.get('base_version') is not None):
                raise AssetError(_('Create the Method before saving a draft.'))
            if req.base_version != (current.version if current else None) or req.revision != (previous['revision'] if previous else None):
                raise AssetConflict('This asset or draft changed. Reload before saving.')
            if current and tuple(map(int,req.version.split('.'))) <= tuple(map(int,current.version.split('.'))):
                raise AssetError('Choose a version newer than the current published version')
            implementation = current.implementation if current else previous['implementation']
            plain = implementation == 'python'
            skill_markdown = req.skill_markdown
            if "skill_markdown" not in req.model_fields_set:
                skill_markdown = previous.get("skill_markdown") if previous else getattr(installed, "skill_markdown", None)
                if skill_markdown:
                    skill_markdown = revised_python_skill(skill_markdown, req.version)
            bundle = _bundle_fields(implementation, skill_markdown)
            tables = _declared_inputs(plain, req.data_inputs)
            if "data_inputs" not in req.model_fields_set and previous and previous.get("data_inputs") is not None:
                tables = {"data_inputs": previous["data_inputs"]}
            value = {'name':name,'base_version':req.base_version,'version':req.version,'content':req.content,
                'implementation':implementation,'revision':uuid4().hex,'actor':actor,
                'space':current.space if current else previous.get('space'), **bundle, **tables,
                'updated_at':datetime.now(timezone.utc).isoformat(),'validation':None}
            if plain:
                value['authoring'] = 'plain'
                value['label'] = current.label if current else previous.get('label', '')
                value['description'] = current.description if current else previous.get('description', '')
            self._write(self._path(name), value)
            return value

    def _same(self, name, revision):
        if self.registry.is_archived(name):
            raise AssetConflict("This Method is archived.")
        value = self.draft(name)
        if not value or value['revision'] != revision:
            raise AssetConflict('The draft changed. Reload it before checking or publishing.')
        installed = self.registry._methods.get(name)
        if (installed.manifest.version if installed else None) != value['base_version']:
            raise AssetConflict('The published asset changed. Rebase this draft explicitly.')
        return value

    async def check(self, name, revision):
        with self.lock:
            value = self._same(name, revision).copy()
        report = await self._validate(value)
        with self.lock:
            current = self._same(name, revision)
            current['validation'] = report
            self._write(self._path(name), current)
        return current

    async def _validate(self, value):
        try:
            active = self.registry._methods.get(value["name"])
            base = getattr(active, "registration", None)
            method = inspect_source(value, base=base)
            for suggested in suggested_methods(method):
                self.registry.plannable(suggested)
            if method.manifest.implementation == "python":
                from .context import Refused
                from .isolation import execute_isolated
                try:
                    signature = (await execute_isolated(value['content'], {}, {}, check=True, timeout=15))['parameters']
                except Refused as exc:
                    raise ValueError(exc.message) from exc
                method = inspect_source(value, base=base, signature=signature)
            registration = getattr(method, "registration", None)
            report = {'status':'pass','scope':'syntax_and_registration_only','analytical_quality_verified':False,
                      'manifest':method.manifest.model_dump(mode="json"),'module':None}
            if registration:
                report['registration'] = registration.model_dump(mode='json')
        except (SyntaxError, ValueError, TypeError) as exc:
            report = {'status':'fail','scope':'syntax_and_registration_only','message':str(exc)[:1200],
                      'analytical_quality_verified':False}
        return report

    def _source_base(self, name, req):
        if self.registry.is_archived(name) or name in self.retired:
            raise AssetConflict("This Method is archived or retired.")
        current = self.registry._methods.get(name)
        draft = self.draft(name)
        previous = self._legacy_publication(name) if current is None else None
        version = current.manifest.version if current else previous["version"] if previous else None
        if req.base_version != version:
            raise AssetConflict("The published Method changed. Reload before saving.", current_version=version)
        if previous and (req.implementation != "python" or req.space != previous.get("space")):
            raise AssetConflict("A migrated Python Method must retain its implementation and team.")
        if req.revision != (draft["revision"] if draft else None):
            raise AssetConflict("A saved draft changed. Reload before saving.")
        return current, draft, previous

    def source_proposal(self, name, req):
        """Normalize an exact publication request without writing a draft or registry."""
        if len(req.content.encode()) > 150_000:
            raise AssetError("Source exceeds the 150 KB limit")
        current, draft, previous = self._source_base(name, req)
        manifest = current.manifest if current else None
        if req.base_version and tuple(map(int, req.version.split("."))) <= tuple(map(int, req.base_version.split("."))):
            raise AssetConflict("Choose a version newer than the current published version.")
        if not current and not draft and not re.fullmatch(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*", name):
            raise AssetError("Use a Method name such as common.weekly_change.")
        base_kind = manifest.implementation if manifest else (draft or {}).get("implementation")
        if base_kind and base_kind != req.implementation:
            raise AssetConflict("An existing Method cannot change implementation.")
        space = manifest.space if manifest else previous.get("space") if previous else draft["space"] if draft else req.space
        if "space" in req.model_fields_set and space != req.space:
            raise AssetConflict("An existing Method cannot change spaces.")
        plain = req.implementation == "python"
        if plain and current and not getattr(current, "plain_authoring", False):
            raise AssetError("A trusted Python registration must be migrated through its project source.")
        guide = req.skill_markdown
        if plain and "skill_markdown" not in req.model_fields_set:
            guide = draft.get("skill_markdown") if draft else getattr(current, "skill_markdown", None)
            if guide:
                guide = revised_python_skill(guide, req.version)
        tables = _declared_inputs(plain, req.data_inputs)
        if "data_inputs" not in req.model_fields_set and draft and draft.get("data_inputs") is not None:
            tables = {"data_inputs": draft["data_inputs"]}
        value = {
            "name": name, "base_version": req.base_version, "version": req.version,
            "content": req.content, "implementation": req.implementation,
            "space": space,
            **_bundle_fields(req.implementation, guide), **tables,
        }
        if plain:
            value.update(
                authoring="plain",
                label=req.label or (manifest.label if manifest else (draft or {}).get("label")) or name,
                description=req.description or (manifest.description if manifest else (draft or {}).get("description")) or "",
            )
        return value, current, draft

    async def write_source(self, name, req, actor, actor_name=None, *, verify_review=None):
        if req.implementation == "python" and not req.reviewed:
            raise AssetError("Review and trust this Python source before running its registration check")
        if req.catalog_review and verify_review is None:
            raise AssetConflict("The reviewed catalog cannot be verified for this publication.")
        with self.lock:
            value, current, draft = self.source_proposal(name, req)
            base = getattr(current, "registration", None)
            if req.expected_definition_sha256:
                from ..recipes.compiler import method_signature
                try:
                    static = inspect_source(value, base=base)
                except (SyntaxError, ValueError, TypeError) as exc:
                    raise AssetConflict("The checked Method differs from the reviewed definition.") from exc
                if method_signature(static) != req.expected_definition_sha256:
                    raise AssetConflict("The checked Method differs from the reviewed definition.")
            value.update(revision=uuid4().hex, actor=actor, updated_at=datetime.now(timezone.utc).isoformat())
        report = await self._validate(value)
        if report["status"] != "pass":
            raise AssetError(report["message"], scope=report["scope"])
        if verify_review:
            # A provider definition can change while the isolated Python import runs.
            await verify_review()
        with self.lock:
            self._source_base(name, req)
            if draft:
                value["supersedes"] = draft["revision"]
            checked = {**value, "validation": report}
            if req.expected_definition_sha256:
                from ..recipes.compiler import method_signature
                if method_signature(self.load(checked)) != req.expected_definition_sha256:
                    raise AssetConflict("The checked Method differs from the reviewed definition.")
            return self._publish(checked, req.note, actor, actor_name)

    def is_managed(self, name, version):
        return any(entry["version"] == version for entry in self.history(name))

    def archive(self, name, base_version, actor):
        with self.lock:
            current = self.registry._methods.get(name)
            if current is None or current.manifest.version != base_version:
                raise AssetConflict("The published Method changed. Reload before archiving.")
            if not self.is_managed(name, base_version):
                raise AssetError("Archive this Method through its project source.")
            if self.draft(name):
                raise AssetConflict("Discard or save the existing draft before archiving.")
            path = self.root / "archived.json"
            archived = json.loads(path.read_text()) if path.exists() else {}
            archived[name] = {"version": base_version, "actor": actor, "archived_at": datetime.now(timezone.utc).isoformat()}
            self._write(path, archived)
            self.registry.archive(name)

    def load(self, entry):
        method = self._load(entry)
        method.manifest.space = entry.get('space')
        method.manifest.retired_by = self.retired.get(entry['name'])
        return method

    def _load(self, entry):
        if entry['implementation'] == 'skill':
            return SkillMethod(entry['content'])
        if entry.get('authoring') == 'plain':
            from .plain import PlainPythonMethod, PlainRegistration

            registration = PlainRegistration.model_validate(entry['validation']['registration'])
            if (registration.manifest.name, registration.manifest.version) != (entry['name'], entry['version']):
                raise AssetError('Checked registration does not match the published Method identity.')
            return PlainPythonMethod(entry['content'], entry['skill_markdown'], registration, origin='managed')
        raise AssetError("Migrate this stored Python Method to SKILL.md and analyze before executing it.")

    def publish(self, name, req, actor, actor_name=None):
        if not req.reviewed:
            raise AssetError('Review this source before publishing it')
        with self.lock:
            value = self._same(name, req.revision)
            if not value.get('validation') or value['validation']['status'] != 'pass':
                raise AssetError('Check this exact draft before publishing')
            return self._publish(value, req.note, actor, actor_name)

    def _publish(self, value, note, actor, actor_name):
        name, version = value["name"], value["version"]
        entries = self.history()
        if (name, version) in self.registry._versions or any(
            entry["name"] == name and entry["version"] == version for entry in entries
        ):
            raise AssetConflict("Published versions are immutable")
        entry = {
            **value, "module": value["validation"].get("module"),
            "published_by": actor, "published_by_name": actor_name,
            "note": (note or "").strip() or None, "published_at": datetime.now(timezone.utc).isoformat(),
        }
        staged = self.registry.copy()
        staged.register(self.load(entry))
        self._write(self.root / "published.json", [*entries, entry])
        self._remember_published_draft(entry)
        self.registry.replace_from(staged)
        return entry
