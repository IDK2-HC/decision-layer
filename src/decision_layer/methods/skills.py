"""Reviewed Markdown methods and guides; loading text never executes it."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..core.models import BoundPairInput, DataInput, MethodGuide, MethodManifest, ResultOutput, ResultPort, RoleSpec, ParamSpec, SkillDatasetContract
from .base import Method


class MethodHeader(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-z][a-z0-9_.-]*$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    description: str = Field(min_length=1)
    label: str = Field(default="", max_length=80)
    suggested_methods: list[str] = Field(default_factory=list)


class SkillHeader(MethodHeader):
    skill_dataset: SkillDatasetContract | None = None
    query_execution: bool = False
    require_matched_comparison: bool = False
    roles: dict[str, RoleSpec] = Field(default_factory=dict)
    parameters: dict[str, ParamSpec] = Field(default_factory=dict)
    # What the Skill hands to later steps (ADR-168); finish_skill_step must fill it from query rows.
    outputs: dict[str, ResultOutput] = Field(default_factory=dict)


class PythonSkillHeader(MethodHeader):
    result_inputs: dict[str, ParamSpec] = Field(default_factory=dict, max_length=12)
    data_inputs: dict[str, DataInput] | None = Field(default=None, max_length=12)
    pair_input: BoundPairInput | None = None
    kind: Literal["query", "stats", "causal"] = "query"
    outputs: list[Literal["table", "estimate"]] = Field(default_factory=lambda: ["table", "estimate"], min_length=1)
    provides: list[str] = Field(default_factory=list)
    requires_packages: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def declared_result_inputs(self):
        for name, spec in self.result_inputs.items():
            paired = self.pair_input and name == self.pair_input.parameter and spec.required and spec.type == "table" and spec.result_port
            if not name.isidentifier() or not (spec.input_contract or spec.recorded_result or paired):
                raise ValueError("Result inputs need a named contract or the declared paired table port")
        return self


def _skill_document(text: str) -> tuple[dict, str]:
    if len(text.encode()) > 100_000:
        raise ValueError("Skill exceeds the 100 KB limit")
    match = re.fullmatch(r"---\r?\n(.*?)\r?\n---\r?\n(.*)", text, re.DOTALL)
    if not match or not match[2].strip():
        raise ValueError("Skill needs YAML frontmatter and non-empty Markdown")
    try:
        header = yaml.safe_load(match[1])
    except yaml.YAMLError as exc:
        raise ValueError("Skill frontmatter must contain valid YAML") from exc
    if not isinstance(header, dict):
        raise ValueError("Skill frontmatter must be a YAML mapping")
    return header, match[2]


def _skill_guide(text: str, header: SkillHeader, body: str) -> MethodGuide:
    return MethodGuide(
        name=header.name, version=header.version, sha256=sha256(text.encode()).hexdigest(),
        markdown=body.strip(), suggested_methods=header.suggested_methods,
    )


def python_skill_header(text: str) -> tuple[PythonSkillHeader, str]:
    header, body = _skill_document(text)
    return PythonSkillHeader.model_validate(header), body


def python_skill_guide(text: str, name: str, version: str, *, manifest=None) -> MethodGuide:
    spec, body = python_skill_header(text)
    if spec.name != name or spec.version != version:
        raise ValueError("Bundled SKILL.md name and version must match the Python Method")
    if manifest is not None:
        for field in spec.model_fields_set & {"data_inputs", "pair_input", "kind", "outputs", "provides", "requires_packages"}:
            if getattr(spec, field) != getattr(manifest, field):
                raise ValueError(f"Compiled {field} must match the Python Method's SKILL.md declaration.")
        if "result_inputs" in spec.model_fields_set and spec.result_inputs != {
            name: value for name, value in manifest.parameters.items()
            if value.input_contract or value.recorded_result or (manifest.pair_input and name == manifest.pair_input.parameter)
        }:
            raise ValueError("Compiled result inputs must match the Python Method's SKILL.md declaration.")
    return _skill_guide(text, spec, body)


def revised_python_skill(text: str, version: str) -> str:
    """Advance the header when a client updates only Python in a bundled Method."""
    try:
        header, body = _skill_document(text)
    except ValueError:
        return text  # Preserve an incomplete draft so its next check can report the error.
    if header.get("version") == version:
        return text
    header["version"] = version
    return "---\n" + yaml.safe_dump(header, allow_unicode=True, sort_keys=False) + "---\n" + body


class SkillMethod(Method):
    def __init__(self, text: str):
        header, body = _skill_document(text)
        header = SkillHeader.model_validate(header)
        if header.outputs and not header.query_execution:
            raise ValueError("Only query_execution Skills can declare outputs: they are filled from query rows")
        if header.require_matched_comparison and (
            not header.query_execution or (
                "parameters" in header.model_fields_set and (
                    "comparison" not in header.parameters
                    or header.parameters["comparison"].type != "date_range"
                )
            )
        ):
            raise ValueError("Matched comparisons require a query Skill with a comparison date range")
        # Query Skills share execution inputs. Authors only need to write the
        # procedure; explicit declarations (including {}) keep their contract.
        roles = header.roles
        parameters = header.parameters
        if header.query_execution:
            if "roles" not in header.model_fields_set:
                roles = {
                    "metric": RoleSpec(kind="measure", default_binding="primary_metric"),
                    "related": RoleSpec(kind="measure", multiple=True, required=False),
                    "dimensions": RoleSpec(kind="dimension", multiple=True, required=False,
                        default_binding="preferred_dimensions",
                        description="Suggested dimensions for the agent, not an enforced query order."),
                }
            if "parameters" not in header.model_fields_set:
                parameters = {
                    "filters": ParamSpec(type="filters", default=[], label="Conditions"),
                    "population": ParamSpec(type="drill_path", default=[], meaning="comparison_population"),
                    "comparison": ParamSpec(type="date_range", label="Comparison period"),
                }
        self.source_text = text
        self.input_origin = ("skill_defaults" if header.query_execution and "roles" not in header.model_fields_set
                             else "skill_frontmatter")
        self.guide = _skill_guide(text, header, body)
        self.manifest = MethodManifest(name=header.name, version=header.version,
            description=header.description, label=header.label, implementation="skill", execution="agent_guided",
            kind="query", roles=roles, parameters=parameters,
            agent_executable=header.query_execution, requires_period=header.query_execution,
            requires_capabilities=["aggregate_queries"] if header.query_execution else [],
            selection_outputs=["selected_group"] if header.query_execution else [],
            outputs=["table"] if header.query_execution else [], result_outputs=header.outputs,
            result_ports={name: ResultPort(path="primary.data" if index == 0 else f"artifacts.{index - 1}.data",
                                           label=output.label, type="table")
                          for index, (name, output) in enumerate(header.outputs.items())},
            require_matched_comparison=header.require_matched_comparison, skill_dataset=header.skill_dataset)

    @classmethod
    def from_file(cls, path: str | Path):
        skill = cls(Path(path).read_text(encoding="utf-8"))
        skill.definition_path = str(Path(path).resolve())
        return skill

    async def run(self, ctx, bindings, params):
        from .registry import InvalidBinding
        raise InvalidBinding("Skill text is not executable. Read its guide and run registered tools on a recorded Run.")


def load_skill_directory(registry, directory: str | Path, *, builtin=False):
    """Operator-owned directory only. No HTTP upload or arbitrary request path."""
    root = Path(directory).resolve(strict=True)
    pending = []
    seen = {m.name for m in registry.manifests()}
    for path in sorted(root.rglob("*.md")):
        if not path.resolve().is_relative_to(root):
            raise ValueError("Skill symlinks must stay inside the configured directory")
        skill = SkillMethod.from_file(path)
        if skill.manifest.name in seen:
            raise ValueError(f"Duplicate Method name: {skill.manifest.name}")
        seen.add(skill.manifest.name)
        pending.append(skill)
    pending_by_name = {skill.manifest.name: skill for skill in pending}
    for skill in pending:
        for name in skill.guide.suggested_methods:
            method = pending_by_name[name] if name in pending_by_name else registry.get(name)
            if method.manifest.implementation != "python" and not method.manifest.agent_executable:
                raise ValueError("Suggested tools must name executable Python Methods or query-executing Skills")
    for skill in pending:
        registry.register(skill, builtin=builtin)
    return registry


def core_skill_guide():
    """Shared tool protocol, snapshotted separately from the analysis procedure."""
    from importlib.resources import files
    text = (files("decision_layer") / "guides" / "analysis-core.md").read_text(encoding="utf-8")
    return MethodGuide(name="analysis-core", version="1.2.2",
        sha256=sha256(text.encode()).hexdigest(), markdown=text)


def get_authoring_guide(name: str) -> dict:
    # Fixed names; callers cannot read arbitrary repository files.
    from importlib.resources import files
    if name not in ("authoring", "cube-query", "analysis-core"):
        from .registry import InvalidBinding
        raise InvalidBinding("Unknown guide", available=["authoring", "cube-query", "analysis-core"])
    content = (files("decision_layer") / "guides" / f"{name}.md").read_text(encoding="utf-8")
    from .. import __version__
    return {"name": name, "package_version": __version__, "sha256": sha256(content.encode()).hexdigest(),
            "markdown": content, "enforcement": "advisory"}
