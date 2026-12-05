"""The same four current definitions shipped in editable projects."""
from importlib.resources import files

from .registry import MethodRegistry
from .skills import SkillMethod


def register_builtins(target: MethodRegistry) -> MethodRegistry:
    from .plain import PlainPythonMethod, register_source

    starters = files("decision_layer") / "starters" / "methods"
    for name in ("ols", "matching"):
        folder = starters / name
        source = folder.joinpath("method.py").read_text(encoding="utf-8")
        guide = folder.joinpath("SKILL.md").read_text(encoding="utf-8")
        implementation = PlainPythonMethod(source, guide, register_source(source, guide))
        target.register(implementation, builtin=True)
    for name in ("metric_lookup", "drilldown"):
        path = starters / name / "SKILL.md"
        target.register(SkillMethod.from_file(path), builtin=True)
    return target
