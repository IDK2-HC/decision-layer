"""Create a marked team project and its Python or Skill entry files."""

from __future__ import annotations
import keyword
from pathlib import Path
import re
from .project import PROJECT_FILE, Project, ProjectConfig, ProjectError


def default_project_name(root: Path):
    name = re.sub(r"[^a-z0-9_]", "_", root.name.lower()).strip("_") or "analysis"
    if name[0].isdigit() or keyword.iskeyword(name) or name == "decision_layer":
        name = "project_" + name
    return name


def init_project(path: str | Path, name: str | None = None, *, empty=False):
    root = Path(path).resolve()
    name = name or default_project_name(root)
    config = ProjectConfig(name=name, config_version=2, include_builtin_methods=False)
    if root.exists() and any(entry.name != ".venv" for entry in root.iterdir()):
        raise ProjectError(f"Directory is not empty: {root}")
    methods = root / "methods"
    methods.mkdir(parents=True)
    (root / PROJECT_FILE).write_text(
        f"config_version: 2\nname: {config.name}\ninclude_builtin_methods: false\n"
    )
    from . import __version__

    (root / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n\n'
        f'[project]\nname = "{name}-methods"\nversion = "0.1.0"\n'
        'requires-python = ">=3.11"\n'
        f'dependencies = ["decision-layer=={__version__}"]\n\n'
        '[project.optional-dependencies]\ntest = ["pytest>=8,<10"]\n\n'
        '[tool.hatch.build.targets.wheel]\npackages = ["methods"]\n'
    )
    (methods / "__init__.py").touch()
    (root / "recipes").mkdir()
    (root / "README.md").write_text(
        f"# {name}\n\n"
        "Edit Skills and Python calculations in `methods/`. Reusable procedures live in `recipes/`.\n"
        + ("" if empty else "Example Methods: analysis.metric_lookup, analysis.drilldown, "
           "stats.regression_adjustment, stats.binary_matching.\n")
        + "Edit calculations and tests together; increment the Method version when changing behavior.\n\n"
        "```sh\npython -m pip install -e '.[test]'\n"
        + ("decision-layer new python rank\n" if empty else "")
        + "decision-layer check\ndecision-layer test\ndecision-layer list\n"
        "decision-layer serve --reload\n```\n\n"
        "Tests use synthetic data and need no server or Cube connection.\n"
        "Connect a Cube and use an authenticated Agent via MCP to execute against data.\n"
        "Follow https://decision-layer-docs.vercel.app/guides/cube for connection and local Agent authentication settings.\n"
        "Use decision-layer list to locate source files. Agent MCP saves managed Method versions separately.\n\n"
        "`decision-layer new python rank` or `decision-layer new skill investigation` to add a definition.\n"
        "Create a Recipe: decision-layer new recipe review --metric cube://connection/model/metric\n"
        "Use --method <registered-name> to choose its first Method. Replace the metric with a catalog reference.\n"
        "Review a local Recipe file and save through Web or MCP to validate and activate a version.\n"
        "Keep the project in Git. Package upgrades never overwrite project files.\n"
        "Runs are stored in .decision-layer/decision_layer.db; Recipes in recipes/.\n"
    )
    if not empty:
        from importlib.resources import files

        template = files("decision_layer") / "starters" / "methods"
        for kind in ("metric_lookup", "drilldown", "ols", "matching"):
            folder = methods / kind
            folder.mkdir()
            (folder / "__init__.py").touch()
            for source in template.joinpath(kind).iterdir():
                if source.name in {
                    "SKILL.md",
                    "method.py",
                    "test_method.py",
                }:
                    (folder / source.name).write_bytes(source.read_bytes())
    (root / ".gitignore").write_text(
        "__pycache__/\n*.pyc\n.pytest_cache/\n*.egg-info/\nbuild/\ndist/\n.venv/\n.decision-layer/\n"
    )
    return Project(root, config)


def new_method(project: Project, kind: str, name: str):
    if kind not in {"python", "skill"}:
        raise ProjectError("Definition kind must be python or skill")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or keyword.iskeyword(name):
        raise ProjectError("Use a Python identifier such as adjusted_difference")
    folder = project.methods_dir / name
    if folder.exists():
        raise ProjectError(f"Definition already exists: {folder}")
    folder.mkdir()
    (folder / "__init__.py").touch()
    identity = f"{project.config.name}.{name}"
    if kind == "python":
        path = folder / "method.py"
        path.write_text(
            "def analyze(data, descending=True):\n"
            '    """Rank observed groups by a selected metric, retaining ties."""\n'
            '    return data.assign(rank=data["value"].rank(method="min", ascending=not descending))\n'
        )
        folder.joinpath("SKILL.md").write_text(
            f"---\nname: {identity}\nversion: 1.0.0\n"
            "description: Rank observed groups by a selected metric.\n---\n\n"
            "# Rank observed groups\n\nCompare the supplied groups and keep ties.\n"
        )
        folder.joinpath("test_method.py").write_text(
            "import pandas as pd\n\nfrom .method import analyze\n\n\n"
            "def test_equal_values_share_a_rank():\n"
            '    data = pd.DataFrame({"group": ["A", "B", "C"], "value": [5, 7, 7]})\n'
            "    original = data.copy(deep=True)\n"
            "    result = analyze(data)\n"
            '    assert result["group"].tolist() == ["A", "B", "C"]\n'
            '    assert result["rank"].tolist() == [3, 1, 1]\n'
            "    pd.testing.assert_frame_equal(data, original)\n\n\n"
            "def test_can_rank_ascending():\n"
            '    data = pd.DataFrame({"group": ["A", "B", "C"], "value": [5, 7, 7]})\n'
            '    assert analyze(data, descending=False)["rank"].tolist() == [1, 2, 2]\n'
        )
    else:
        path = folder / "SKILL.md"
        path.write_text(
            f"---\nname: {identity}\nversion: 1.0.0\n"
            "description: Inspect a governed metric for a selected period.\n"
            "query_execution: true\n---\n\n"
            "# Inspect the selected metric\n\n"
            "1. Confirm the metric meaning and period with the user.\n"
            "2. Query the bound metric through the recorded Cube tools.\n"
            "3. Report only observed values with query evidence and limitations.\n"
            "4. Stop and ask when a required input is ambiguous or unavailable.\n"
        )
    return path


def new_recipe(project: Project, name: str, metric: str, method: str, registry):
    """Create a reviewable draft using the same configuration as the Web editor."""
    import yaml
    from .core.models import Recipe, SemanticScope, PlanStep
    from .recipes.configuration import configure_step
    from .recipes.authoring import validate_recipe

    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}", name):
        raise ProjectError("Use a Recipe name such as metric_review")
    manifest = registry.plannable(method).manifest
    recipe = Recipe(name=name, version="1.0.0", status="draft", mode="pipeline",
        description="Describe the recurring question this procedure answers.",
        semantic_scope=SemanticScope(primary_metric=metric),
        steps=[PlanStep(id="inspect", method=method, method_version=manifest.version,
            purpose="Describe what to inspect and when to stop.", purpose_context="procedure")])
    recipe = configure_step(recipe, 0, registry=registry)
    validate_recipe(recipe, registry=registry)
    folder = project.root / "recipes"
    folder.mkdir(exist_ok=True)
    path = folder / f"{name}.yaml"
    with path.open("x") as output:
        output.write("# Edit this local procedure, run decision-layer check, then submit it for validated save.\n")
        yaml.safe_dump(recipe.model_dump(mode="json", exclude_defaults=True), output,
                       sort_keys=False, allow_unicode=True)
    return path
