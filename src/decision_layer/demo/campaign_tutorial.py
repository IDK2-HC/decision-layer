"""Install the edited-file tutorial and compile its Recipe without running it."""

from hashlib import sha256
from importlib.resources import files
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import yaml

from ..core.models import DataInput, MethodManifest, ParamSpec, RoleSpec
from ..methods.plain import PlainRegistration, ResultLayout, digest
from ..methods.skills import SkillHeader
from .client import request
from .upgrade import _file_hashes

NAME = "complete-journey-campaign-review"
_ASSETS = files(__package__).joinpath("assets", "tutorial")
_LABELS = yaml.safe_load(_ASSETS.joinpath("labels.ko.yaml").read_text(encoding="utf-8"))
_TUTORIAL_METHODS = ("campaign_rank", "campaign_drilldown", "campaign_ols", "campaign_answer")
_STARTERS = ("metric_lookup", "drilldown", "ols", "matching")
# Match only stock files from the released demo or the earlier Korean rehearsal.
_STOCK_RECIPES = {
    "1.0.0": "ec1bc79199bb328eaf8536da8337f9002fb9c7f3ed9f331a62aef1f38da37660",
    "1.0.1": "ae235c8bc62682468d9a6aa462ba95e97452d52aca80527562640659f85d101c",
}
_STOCK_METHODS = {
    "metric_lookup": "531fc023ff4e8e2805162caac15dee691681c3af803e73afd71d624d31638ac2",
    "drilldown": "28cf34a5bd7f453c7c73afd28e6105f0c26ab764d5369e82e154df98cf6719df",
    "ols": "0c2af6f7f2810b31c18471759e3c12f272689532fbd65c3dae2176031bd4e770",
    "matching": "9b53d25b595cba59d7417c083fca26b2671d561e65ee9ae57da59c8e7a967502",
    "campaign_rank": "89c8cdb7f42a3ab00fc1babe3057451ae582c732a92bf847f56255468c477933",
    "campaign_drilldown": "0bf8e9957931c104fd397a6a72d53a1f1a8e0aefa71492bd59af98f13e7238f8",
    "campaign_ols": "7cced74ec3f8eb4c87811399c6b4b12ecce90a34f0807ee5bc31fa71f376cdf1",
    "campaign_answer": "a3d13267740369f834bb11104772f4b3b31c04dcee16a92675c24d5a17c0c6de",
}

_REHEARSAL_METHODS = {
    "campaign_rank": "c30f289753ae232cf7e91d9d444f1ec12083d28f5c45a0376ae2c99df76980e0",
    "campaign_drilldown": "ef5475b79c748fdf1e4b87137614068585934fc870afe484da59c2dff792e66a",
    "campaign_ols": "982ffcdfcd9354b2ff229217239f26b041590874c2f026e1103bc94b061b3f0c",
    "campaign_answer": "d91023e3ddce80760f8c52285e8e9668c256567cd34ce20a5d3ce48639f770c8",
}

_CAMPAIGN = RoleSpec(kind="dimension", label=_LABELS["campaign_id"])
_TARGET = RoleSpec(kind="dimension", data_type="number", label=_LABELS["targeted"])
_PRIOR_RECEIPTS = RoleSpec(kind="measure", label=_LABELS["pre_sales_mean"])
_PRIOR_BASKETS = RoleSpec(kind="measure", label=_LABELS["pre_frequency_mean"])


def _rank_inputs():
    columns = {
        "campaign_id": _CAMPAIGN,
        "targeted": _TARGET,
        "sample_count": RoleSpec(kind="measure", label=_LABELS["sample_count"]),
        "pre_sales_mean": _PRIOR_RECEIPTS,
        "pre_frequency_mean": _PRIOR_BASKETS,
    }
    return DataInput(columns=columns, require_complete=True)


def _cohort_inputs():
    columns = {
        "campaign_id": _CAMPAIGN,
        "observation_id": RoleSpec(
            kind="entity", label=_LABELS["observation_id"]
        ),
        "targeted": _TARGET,
        "pre_sales_mean": _PRIOR_RECEIPTS,
        "pre_frequency_mean": _PRIOR_BASKETS,
        "post_sales_mean": RoleSpec(kind="measure", label=_LABELS["post_sales_mean"]),
    }
    return DataInput(
        columns=columns,
        entity="observation_id",
        filters_parameter="campaign_filters",
        minimum_rows=60,
        require_complete=True,
    )


def _registration(source, guide, inputs, *, layout=None):
    header = SkillHeader.model_validate(yaml.safe_load(guide.split("---", 2)[1]))
    parameters = {}
    if filters := inputs.filters_parameter:
        parameters[filters] = ParamSpec(
            type="filters",
            required=True,
            result_port="confirmed_campaign",
            semantic_role="campaign_id",
            label=_LABELS["confirmed_campaign"],
        )
    manifest = MethodManifest(
        name=header.name,
        version=header.version,
        label=header.label,
        description=header.description,
        kind="query" if layout else "stats",
        execution="dataframe",
        requires_period=True,
        requires_capabilities=["aggregate_queries"],
        roles=inputs.columns,
        parameters=parameters,
        outputs=["table"] if layout else ["estimate"],
        selection_outputs=[layout.ranked_output] if layout else [],
        data_inputs={"data": inputs},
    )
    return PlainRegistration(
        manifest=manifest, source_sha256=digest(source), layout=layout
    )


def _marker(project):
    marker = project.root / ".decision-layer" / "campaign-tutorial"
    if marker.is_symlink() or not marker.resolve().is_relative_to(
        project.root.resolve()
    ):
        raise ValueError("The tutorial marker must stay inside the sample project.")
    return marker


def installed(project):
    return _marker(project).is_file()


def install(project):
    """Copy the bundled Methods once for a new Complete Journey demo."""
    if installed(project):
        return
    _write_tutorial_methods(project.methods_dir)
    marker = _marker(project)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("prepared\n", encoding="utf-8")


def _write_tutorial_methods(directory):
    assets = _ASSETS.joinpath("methods")
    rank_layout = ResultLayout(
        title=_LABELS["campaign_candidates"],
        keys={"campaign_id": "campaign_id"},
        detail_title=_LABELS["prior_group_differences"],
        ranked_output="campaign_candidates",
        ranking_role="campaign_id",
        ranking_input="data",
    )
    registrations = {
        "campaign_rank": (_rank_inputs(), rank_layout),
        "campaign_ols": (_cohort_inputs(), None),
    }
    for name in _TUTORIAL_METHODS:
        method = assets.joinpath(name)
        target = directory / name
        if target.is_symlink() or not target.resolve().is_relative_to(
            directory.resolve()
        ):
            raise ValueError(f"Tutorial Methods must stay inside the project: {target}")
        target.mkdir(parents=True, exist_ok=True)
        guide = method.joinpath("SKILL.md").read_text(encoding="utf-8")
        if method.name in registrations:
            inputs, layout = registrations[method.name]
            source = method.joinpath("method.py").read_text(encoding="utf-8")
            compiled = _registration(source, guide, inputs, layout=layout)
            _install_file(target / "method.py", source)
            _install_file(
                target / "compiled-method.json",
                compiled.model_dump_json(indent=2) + "\n",
            )
        _install_file(target / "SKILL.md", guide)


def _stock_recipe(project, version):
    recipes = project.root / "recipes"
    recipe = recipes / f"{NAME}@{version}.yaml"
    return (
        not recipes.is_symlink()
        and recipe.is_file()
        and not recipe.is_symlink()
        and sha256(recipe.read_bytes()).hexdigest() == _STOCK_RECIPES[version]
    )


def localize_stock_methods(project):
    """Install Korean demo definitions and retain the old exact Method versions."""
    history = project.root / "release_history"
    if (
        history.is_symlink()
        or (history.exists() and not history.is_dir())
        or project.methods_dir.is_symlink()
    ):
        return

    def stock(name, prefix, checksums):
        original = history / f"{prefix}-{name}"
        hashes = _file_hashes(project.methods_dir / name)
        return (
            not original.exists()
            and not original.is_symlink()
            and bool(hashes)
            and digest(json.dumps(hashes, sort_keys=True)) == checksums[name]
        )

    starters = [name for name in _STARTERS if stock(name, "demo-en", _STOCK_METHODS)]
    source = next(
        (
            (version, prefix)
            for version, prefix, checksums in (
                ("1.0.0", "demo-en", _STOCK_METHODS),
                ("1.0.1", "demo-ko", _REHEARSAL_METHODS),
            )
            if _stock_recipe(project, version)
            and all(stock(name, prefix, checksums) for name in _TUTORIAL_METHODS)
        ),
        None,
    )
    names = {name: "demo-en" for name in starters}
    if source:
        base_version, prefix = source
        names.update(dict.fromkeys(_TUTORIAL_METHODS, prefix))
    if not names:
        return

    with TemporaryDirectory(prefix=".demo-localization-", dir=project.root) as folder:
        staged = Path(folder)
        if source:
            _write_tutorial_methods(staged)
        for name in starters:
            shutil.copytree(
                project.methods_dir / name, staged / name,
                ignore=shutil.ignore_patterns("__pycache__"),
            )
            (staged / name / "SKILL.md").write_bytes(
                _ASSETS.joinpath("starters", name, "SKILL.md").read_bytes()
            )
        history.mkdir(exist_ok=True)
        moved = []
        try:
            for name, prefix in names.items():
                target = project.methods_dir / name
                original = history / f"{prefix}-{name}"
                target.replace(original)
                moved.append((target, original))
                (staged / name).replace(target)
            if source:
                ready = staged / "campaign-tutorial"
                ready.write_text(f"localizing:{base_version}\n", encoding="utf-8")
                ready.replace(_marker(project))
        except Exception:
            for target, original in reversed(moved):
                if target.exists():
                    target.replace(staged / target.name)
                original.replace(target)
            raise


def _install_file(path, content):
    if path.is_symlink():
        raise ValueError(f"Tutorial setup does not follow a symbolic link: {path}")
    if path.exists():
        if path.read_text(encoding="utf-8") != content:
            raise ValueError(f"Tutorial setup would overwrite an existing file: {path}")
    else:
        path.write_text(content, encoding="utf-8")


def seed_recipe(client, project):
    """Activate the seed against the sample catalog, preserving later user changes."""
    marker = _marker(project)
    if not installed(project):
        return
    state = marker.read_text(encoding="utf-8")
    if state == "seeded\n":
        return
    path = f"/recipes/{NAME}"
    response = client.get(path)
    missing = response.status_code == 404
    if not missing:
        response.raise_for_status()
    base_version = state.strip().removeprefix("localizing:")
    upgrade = (
        not missing
        and state.startswith("localizing:")
        and base_version in _STOCK_RECIPES
        and response.json().get("version") == base_version
        and _stock_recipe(project, base_version)
    )
    if missing or upgrade:
        recipe = yaml.safe_load(
            _ASSETS.joinpath("recipe.yaml").read_text(encoding="utf-8")
        )
        request(client, "PUT", path, json={
            "recipe": recipe, "base_version": base_version if upgrade else None,
        })
    marker.write_text("seeded\n", encoding="utf-8")
