"""Versioned Method source and compatibility with managed drafts."""
import asyncio
from copy import copy
from datetime import datetime, timezone
from hashlib import sha256
import importlib
import json
import os
from pathlib import Path
import re
import sys
import threading
from uuid import uuid4
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from ..core.errors import DecisionLayerError
from ..core.models import DataInput
from ..i18n import _
from .base import Method
from .skills import SkillMethod, attach_python_skill, python_skill_guide, revised_python_skill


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


def import_method(module_name, name, version):
    module = importlib.import_module(module_name)
    items = getattr(module, "METHODS", (getattr(module, "METHOD", None),))
    if not isinstance(items, (list, tuple)) or len(items) != 1 or not isinstance(items[0], Method):
        raise ValueError("Export one registered Method as METHOD or in METHODS")
    method = copy(items[0])
    if hasattr(method, "source_snapshot"):del method.source_snapshot
    if method.manifest.name != name or method.manifest.implementation != 'python':
        raise ValueError('The Python export must keep this Method name and implementation')
    method.manifest = method.manifest.model_copy(deep=True, update={'version': version})
    from .registry import MethodRegistry
    trial = MethodRegistry();trial.register(method)
    return method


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
            package = self.root / 'dl_method_assets'
            package.mkdir(exist_ok=True)
            (package / '__init__.py').touch(exist_ok=True)
            if 'dl_method_assets' in sys.modules:
                paths = sys.modules['dl_method_assets'].__path__
                if str(package) not in paths:paths.append(str(package))
            if str(self.root) not in sys.path:
                sys.path.insert(0, str(self.root))
            history = self.history()
            for entry in sorted(history, key=lambda item: tuple(map(int, item["version"].split(".")))):
                self._remember_published_draft(entry)
                method = self.load(entry)
                current = self.registry._methods.get(method.manifest.name)
                if current and current.manifest.version == method.manifest.version:
                    raise AssetConflict('Installed and UI assets share a version. Review the source ownership and publish a distinct version before startup.')
                activate = activate_publications and (current is None or tuple(map(int,method.manifest.version.split('.'))) >= tuple(map(int,current.manifest.version.split('.'))))
                self.registry.register(method, activate=activate)
            registered = {name for name, _ in self.registry._versions}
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
            plain = req.authoring == 'plain' and req.implementation == 'python'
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
            if req.name in self.registry._methods or self.registry.is_archived(req.name) or previous:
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
            plain = implementation == 'python' and (
                req.authoring == 'plain' or (previous or {}).get('authoring') == 'plain'
                or getattr(installed, 'plain_authoring', False)
            )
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

    def _module(self, value):
        # Version is managed registration metadata, appended visibly to the installed module.
        content = value['content'] + '\n\n' + (
            'METHODS = globals().get("METHODS", [globals().get("METHOD")])\n'
            'for _dl_registered_method in METHODS:\n'
            f'    _dl_registered_method.manifest = _dl_registered_method.manifest.model_copy(update={{"version": {value["version"]!r}}})\n')
        compile(content, '<method draft>', 'exec')
        digest = sha256(content.encode()).hexdigest()
        module = 'dl_method_assets.a_' + digest
        path = self.root / 'dl_method_assets' / ('a_' + digest + '.py')
        if path.exists() and path.read_text() != content:
            raise AssetConflict('Immutable code file does not match its hash')
        if not path.exists():path.write_text(content)
        return module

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
        name = value["name"]
        try:
            registration = None
            if value['implementation'] == 'skill':
                method = SkillMethod(value['content'])
                if method.manifest.name != name or method.manifest.version != value['version']:
                    raise ValueError('Skill name/version must match the publication fields')
                for suggested in method.guide.suggested_methods:self.registry.plannable(suggested)
                manifest = method.manifest.model_dump(mode='json')
                module = None
            elif value.get('authoring') == 'plain':
                from .context import Refused
                from .isolation import execute_isolated
                from .plain import create_registration, revise_registration

                if not value.get('skill_markdown'):
                    raise ValueError('A plain Python Method requires its SKILL.md guide.')
                guide = python_skill_guide(value['skill_markdown'], name, value['version'])
                for suggested in guide.suggested_methods:
                    if suggested != name:
                        self.registry.plannable(suggested)
                try:
                    signature = (await execute_isolated(value['content'], {}, {}, check=True, timeout=15))['parameters']
                except Refused as exc:
                    raise ValueError(exc.message) from exc
                active = self.registry._methods.get(name)
                base = getattr(active, 'registration', None)
                raw = value.get('data_inputs')
                data_inputs = {name: DataInput.model_validate(spec) for name, spec in raw.items()} if raw else None
                if base is not None:
                    metadata = {key: value[key] for key in ("label", "description") if value.get(key)}
                    base = base.model_copy(update={"manifest": base.manifest.model_copy(update=metadata)})
                    registration = revise_registration(base, value['content'], value['version'], signature, data_inputs)
                else:
                    registration = create_registration(
                        value['content'], name=name, version=value['version'],
                        label=value.get('label') or name, description=value.get('description') or guide.markdown[:300],
                        parameters=signature, data_inputs=data_inputs,
                    )
                manifest, module = registration.manifest.model_dump(mode='json'), None
            else:
                if skill_markdown := value.get("skill_markdown"):
                    guide = python_skill_guide(skill_markdown, name, value["version"])
                    for suggested in guide.suggested_methods:
                        if suggested != name:
                            self.registry.plannable(suggested)
                module = self._module(value)
                from ..project import project_import_roots
                env = {k:v for k,v in os.environ.items() if k in {'PATH','LANG','LC_ALL','TMPDIR','TMP','TEMP','MPLCONFIGDIR'}}
                env['PYTHONPATH'] = os.pathsep.join(dict.fromkeys([str(self.root),*sys.path]))
                process = await asyncio.create_subprocess_exec(sys.executable, '-m', 'decision_layer.methods.asset_worker',
                    module, name, value['version'], json.dumps(project_import_roots()), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env)
                try:
                    stdout, stderr = await asyncio.wait_for(process.communicate(), 15)
                except asyncio.TimeoutError:
                    process.kill();await process.wait()
                    raise ValueError('Python registration exceeded the 15 second limit')
                if process.returncode:
                    raise ValueError('Python import/registration failed: ' + stderr.decode(errors='replace')[-700:])
                manifest = json.loads(stdout.decode().split('DL_ASSET_MANIFEST:')[-1])
            report = {'status':'pass','scope':'syntax_and_registration_only','analytical_quality_verified':False,
                      'manifest':manifest,'module':module}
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
        if req.base_version != (current.manifest.version if current else None):
            raise AssetConflict("The published Method changed. Reload before saving.")
        if req.revision != (draft["revision"] if draft else None):
            raise AssetConflict("A saved draft changed. Reload before saving.")
        return current, draft

    async def write_source(self, name, req, actor, actor_name=None):
        if req.implementation == "python" and not req.reviewed:
            raise AssetError("Review and trust this Python source before running its registration check")
        if len(req.content.encode()) > 150_000:
            raise AssetError("Source exceeds the 150 KB limit")
        with self.lock:
            current, draft = self._source_base(name, req)
            manifest = current.manifest if current else None
            if current and tuple(map(int, req.version.split("."))) <= tuple(map(int, manifest.version.split("."))):
                raise AssetConflict("Choose a version newer than the current published version.")
            if not current and not draft and not re.fullmatch(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*", name):
                raise AssetError("Use a Method name such as common.weekly_change.")
            base_kind = manifest.implementation if manifest else (draft or {}).get("implementation")
            if base_kind and base_kind != req.implementation:
                raise AssetConflict("An existing Method cannot change implementation.")
            space = manifest.space if manifest else draft["space"] if draft else req.space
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
                "revision": uuid4().hex, "actor": actor, "space": space,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                **_bundle_fields(req.implementation, guide), **tables,
            }
            if plain:
                value.update(
                    authoring="plain",
                    label=req.label or (manifest.label if manifest else (draft or {}).get("label")) or name,
                    description=req.description or (manifest.description if manifest else (draft or {}).get("description")) or "",
                )
        report = await self._validate(value)
        if report["status"] != "pass":
            raise AssetError(report["message"], scope=report["scope"])
        with self.lock:
            self._source_base(name, req)
            if draft:
                value["supersedes"] = draft["revision"]
            return self._publish({**value, "validation": report}, req.note, actor, actor_name)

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
        # Never accept arbitrary module names from a request or edited metadata path.
        if not re.fullmatch(r'dl_method_assets\.a_[0-9a-f]{64}', entry['module']):
            raise AssetError('Invalid managed module')
        path = self.root / 'dl_method_assets' / (entry['module'].split('.')[-1] + '.py')
        content = path.read_text()
        if sha256(content.encode()).hexdigest() != entry['module'].rsplit('_',1)[-1]:
            raise AssetError('Published source does not match its immutable hash')
        method = import_method(entry['module'], entry['name'], entry['version'])
        if skill_markdown := entry.get("skill_markdown"):
            attach_python_skill(method, skill_markdown)
        from .source import capture_source
        method.source_snapshot = capture_source(method)
        method.source_snapshot.origin = 'managed'
        method.source_snapshot.available = True
        from ..core.models import SourceFile
        files = method.source_snapshot.files
        if not files or files[0].name != entry['module']:
            method.source_snapshot.files = [SourceFile(name=entry['module'], content=content,
                sha256=sha256(content.encode()).hexdigest()), *files]
        method.source_snapshot.editor_content = method.source_snapshot.authoring_content or entry['content']
        return method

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
