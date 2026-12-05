"""One project loader for local development, CLI inspection and API startup."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass
from hashlib import sha256
import importlib
from importlib.machinery import ModuleSpec
import json
import keyword
from pathlib import Path
import sys
from types import ModuleType

from pydantic import BaseModel, ConfigDict, Field, field_validator
import yaml

from .methods.base import Method
from .methods.registry import InvalidBinding, MethodRegistry
from .methods.skills import SkillMethod, attach_python_skill

PROJECT_FILE = "decision-layer.yaml"
_IMPORT_ROOTS: set[str] = set()


def project_import_roots():
    """Trusted flat projects needed to restore callable imports in a worker."""
    return tuple(sorted(_IMPORT_ROOTS))


def _project_namespace(root):
    return "_dl_project_" + sha256(str(root).encode()).hexdigest()[:24]


def prepare_project_imports(roots):
    """Give each project its own package without requiring a matching folder."""
    for value in roots:
        root = Path(value).resolve()
        name = _project_namespace(root)
        if name not in sys.modules:
            package = ModuleType(name)
            package.__path__ = [str(root)]
            package.__package__ = name
            package.__spec__ = ModuleSpec(name, loader=None, is_package=True)
            sys.modules[name] = package
        elif list(getattr(sys.modules[name], "__path__", [])) != [str(root)]:
            raise ProjectError("Project import namespace points to another directory")
        _IMPORT_ROOTS.add(str(root))


class ProjectError(ValueError):
    """An invalid project or definition, with its source location."""


class ProjectConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    config_version: int = Field(default=1, ge=1, le=2)
    include_builtin_methods: bool = True
    method_groups: dict[str, str] = Field(default_factory=dict)
    # Method → the Method that replaces it. A retired Method stays installed so past Recipe versions
    # and Runs still read it; new Recipe steps cannot use it and tool lists leave it out.
    retired_methods: dict[str, str] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        if keyword.iskeyword(value) or value == "decision_layer":
            raise ValueError(
                "Choose a project name other than a Python keyword or decision_layer"
            )
        return value


@dataclass(frozen=True)
class Project:
    root: Path
    config: ProjectConfig

    @property
    def methods_dir(self):
        if self.config.config_version == 2:
            return self.root / "methods"
        return self.root / self.config.name / "methods"

    @classmethod
    def find(cls, path: str | Path | None = None, *, required=True):
        """Explicit paths name a project; otherwise search cwd and its parents."""
        start = Path(path).resolve() if path is not None else Path.cwd().resolve()
        candidates = [start] if path is not None else [start, *start.parents]
        if start.is_file():
            if start.name != PROJECT_FILE:
                raise ProjectError(f"Expected {PROJECT_FILE}: {start}")
            candidates = [start.parent]
        for root in candidates:
            config_path = root / PROJECT_FILE
            if config_path.is_file():
                try:
                    config = ProjectConfig.model_validate(
                        yaml.safe_load(config_path.read_text())
                    )
                except (ValueError, yaml.YAMLError) as exc:
                    raise ProjectError(f"{config_path}: {exc}") from exc
                project = cls(root, config)
                if not project.methods_dir.is_dir():
                    raise ProjectError(
                        f"Missing definitions directory: {project.methods_dir}"
                    )
                if not project.methods_dir.resolve().is_relative_to(root):
                    raise ProjectError(
                        f"Definitions directory must stay inside the project: {project.methods_dir}"
                    )
                return project
        if required:
            raise ProjectError(
                f"No {PROJECT_FILE} found at {start}. Run decision-layer init <directory>."
            )
        return None

    def _paths(self):
        """Only method.py and SKILL.md are entries; helper files are not scanned."""
        root = self.methods_dir
        for path in root.rglob("*"):
            if not path.resolve().is_relative_to(root.resolve()):
                raise ProjectError(f"Definition paths must stay inside {root}: {path}")
        python = set(root.rglob("method.py"))
        guides = [path for path in root.rglob("SKILL.md") if path.with_name("method.py") not in python]
        return sorted([*python, *guides])

    def _import(self, path):
        registration = path.with_name("compiled-method.json")
        if registration.is_file():
            from .methods.plain import PlainPythonMethod, PlainRegistration

            return PlainPythonMethod(
                path.read_text(encoding="utf-8"), path.with_name("SKILL.md").read_text(encoding="utf-8"),
                PlainRegistration.model_validate_json(registration.read_text(encoding="utf-8")),
            )
        parts = path.relative_to(self.root).with_suffix("").parts
        if any(not part.isidentifier() or keyword.iskeyword(part) for part in parts):
            raise ProjectError(
                f"Python definition directories must be identifiers: {path}"
            )
        importlib.invalidate_caches()
        if self.config.config_version == 2:
            prepare_project_imports([self.root])
            namespace = _project_namespace(self.root)
            module_name = ".".join([namespace, *parts])
        else:
            if str(self.root) not in sys.path:
                sys.path.insert(0, str(self.root))
            package = importlib.import_module(self.config.name)
            package_paths = {
                Path(p).resolve() for p in getattr(package, "__path__", [])
            }
            if self.root / self.config.name not in package_paths:
                raise ProjectError(
                    f"Package {self.config.name!r} is already imported from another project; use a distinct name or restart Python"
                )
            module_name = ".".join(parts)
        module = importlib.import_module(module_name)
        if Path(module.__file__).resolve() != path.resolve():
            raise ProjectError(f"Module resolves to another file: {path}")
        method = getattr(module, "METHOD", None)
        if method is None:
            methods = getattr(module, "METHODS", ())
            if isinstance(methods, (list, tuple)) and len(methods) == 1:
                method = methods[0]
        if not isinstance(method, Method):
            raise ProjectError(f"{path}: export one registered Python Method")
        if method.manifest.implementation != "python":
            raise ProjectError(
                f"{path}: Python entries must export a Python Method; use SKILL.md for Skills"
            )
        guide = path.with_name("SKILL.md")
        if guide.is_file():
            method = copy(method)
            attach_python_skill(method, guide.read_text(encoding="utf-8"))
        return method

    def _load_skill(self, path):
        skill = SkillMethod.from_file(path)
        compiled = path.with_name("compiled-method.json")
        if compiled.is_file():
            from .core.models import MethodManifest

            metadata = json.loads(compiled.read_text(encoding="utf-8"))
            manifest = MethodManifest.model_validate(metadata["manifest"])
            if (manifest.implementation, manifest.name, manifest.version, metadata["source_sha256"]) != (
                "skill", skill.manifest.name, skill.manifest.version, skill.guide.sha256,
            ):
                raise ProjectError("Compiled Skill does not match this version and source")
            skill.manifest = manifest
            skill.input_origin = "compiled_registration"
            skill.plain_authoring = True
        return skill

    def _register_release_history(self, registry):
        """Keep operator-installed earlier releases available by exact version."""
        history = self.root / "release_history"
        if not history.is_dir():
            return
        if not history.resolve().is_relative_to(self.root):
            raise ProjectError("Release history must stay inside the project")
        def version(value):
            return tuple(int(part) for part in value.split("."))
        for folder in sorted(history.iterdir()):
            if not folder.is_dir() or folder.name.startswith("__"):
                continue
            if any(not item.resolve().is_relative_to(history) for item in folder.rglob("*")):
                raise ProjectError("Historical Method files must stay inside release_history")
            code, guide = folder / "method.py", folder / "SKILL.md"
            if code.is_file():
                method = self._import(code)
            elif guide.is_file():
                method = self._load_skill(guide)
            else:
                continue
            active = registry.get(method.manifest.name)
            if active.manifest.implementation != method.manifest.implementation:
                raise ProjectError("A historical Method must retain its implementation kind")
            versions = (*getattr(method, "previous_versions", ()), method)
            for retired in versions:
                ref = (retired.manifest.name, retired.manifest.version)
                if (ref[0] != active.manifest.name or version(ref[1]) >= version(active.manifest.version)
                        or ref in registry._versions):
                    raise ProjectError(f"Invalid historical Method version {ref!r}")
                retired.definition_group = active.definition_group
                registry.register(retired, activate=False)
            active.previous_versions = (*getattr(active, "previous_versions", ()), *versions)

    def load(self, registry: MethodRegistry):
        """Validate all entries against a copy, then register them together."""
        staged = registry.copy(
            include_builtin_methods=self.config.include_builtin_methods
        )
        methods, skills, sources = [], [], {}
        for path in self._paths():
            try:
                method = (
                    self._import(path)
                    if path.name == "method.py"
                    else self._load_skill(path)
                )
                method.definition_path = str(path)
                method.definition_group = self.config.method_groups.get(method.manifest.name)
                method.manifest.retired_by = self.config.retired_methods.get(method.manifest.name)
                name = method.manifest.name
                if name in sources or any(
                    m.name == name for m in staged.manifests()
                ):
                    raise ProjectError(f"Duplicate Method name {name!r} at {path}")
                sources[name] = path
                (methods if path.name == "method.py" else skills).append(method)
            except Exception as exc:
                raise ProjectError(f"{path}: {exc}") from exc
        unknown = set(self.config.method_groups) - set(sources)
        if (set(self.config.retired_methods) | set(self.config.retired_methods.values())) - set(sources):
            raise ProjectError("retired_methods must name discovered Methods and their replacements")
        if unknown or any(not group.strip() or group != group.strip() for group in self.config.method_groups.values()):
            raise ProjectError("method_groups must reference discovered Methods and non-empty group names")
        for method in methods + skills:
            try:
                seen_versions = {method.manifest.version}
                for previous in getattr(method, "previous_versions", ()):
                    if (not isinstance(previous, Method)
                        or previous.manifest.name != method.manifest.name
                        or previous.manifest.version in seen_versions
                        or previous.manifest.implementation != method.manifest.implementation):
                        raise ProjectError(f"Invalid previous version of {method.manifest.name}")
                    seen_versions.add(previous.manifest.version)
                    previous.definition_group = method.definition_group
                    staged.register(previous, activate=False)
                staged.register(method)
            except Exception as exc:
                raise ProjectError(f"{sources[method.manifest.name]}: {exc}") from exc
        self._register_release_history(staged)
        for skill in methods + skills:
            guide = getattr(skill, "guide", None)
            for name in guide.suggested_methods if guide else ():
                try:
                    target = staged.get(name)
                except InvalidBinding as exc:
                    raise ProjectError(
                        f"{sources[skill.manifest.name]}: unknown suggested Method {name!r}"
                    ) from exc
                if (
                    target.manifest.implementation != "python"
                    and not target.manifest.agent_executable
                ):
                    raise ProjectError(
                        f"{sources[skill.manifest.name]}: suggested Method {name!r} is not executable"
                    )
        registry.replace_from(staged)
        return sources
