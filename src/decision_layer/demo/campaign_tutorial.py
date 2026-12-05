"""Install the edited-file tutorial and compile its Recipe without running it."""

from importlib.resources import files

import yaml

from ..core.models import DataInput, MethodManifest, ParamSpec, RoleSpec
from ..methods.plain import PlainRegistration, ResultLayout, digest
from ..methods.skills import SkillHeader
from .client import request

NAME = "complete-journey-campaign-review"
_ASSETS = files(__package__).joinpath("assets", "tutorial")

_CAMPAIGN = RoleSpec(kind="dimension", label="Campaign")
_TARGET = RoleSpec(kind="dimension", data_type="number", label="Target-list membership")
_PRIOR_RECEIPTS = RoleSpec(kind="measure", label="Prior 30-day receipts")
_PRIOR_BASKETS = RoleSpec(kind="measure", label="Prior 30-day basket count")


def _rank_inputs():
    columns = {
        "campaign_id": _CAMPAIGN,
        "targeted": _TARGET,
        "sample_count": RoleSpec(kind="measure", label="Eligible households"),
        "pre_sales_mean": _PRIOR_RECEIPTS,
        "pre_frequency_mean": _PRIOR_BASKETS,
    }
    return DataInput(columns=columns, require_complete=True)


def _cohort_inputs():
    columns = {
        "campaign_id": _CAMPAIGN,
        "observation_id": RoleSpec(
            kind="entity", label="Campaign household observation"
        ),
        "targeted": _TARGET,
        "pre_sales_mean": _PRIOR_RECEIPTS,
        "pre_frequency_mean": _PRIOR_BASKETS,
        "post_sales_mean": RoleSpec(kind="measure", label="Subsequent 30-day receipts"),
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
            label="Verified campaign",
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
    assets = _ASSETS.joinpath("methods")
    rank_layout = ResultLayout(
        title="Campaign candidates",
        keys={"campaign_id": "campaign_id"},
        detail_title="Prior group differences",
        ranked_output="campaign_candidates",
        ranking_role="campaign_id",
        ranking_input="data",
    )
    registrations = {
        "campaign_rank": (_rank_inputs(), rank_layout),
        "campaign_ols": (_cohort_inputs(), None),
    }
    for name in (
        "campaign_rank",
        "campaign_drilldown",
        "campaign_ols",
        "campaign_answer",
    ):
        method = assets.joinpath(name)
        target = project.methods_dir / name
        if target.is_symlink() or not target.resolve().is_relative_to(
            project.root.resolve()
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
    marker = _marker(project)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("prepared\n", encoding="utf-8")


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
    if not installed(project) or marker.read_text(encoding="utf-8") == "seeded\n":
        return
    path = f"/recipes/{NAME}"
    response = client.get(path)
    if response.status_code == 404:
        recipe = yaml.safe_load(
            _ASSETS.joinpath("recipe.yaml").read_text(encoding="utf-8")
        )
        request(client, "PUT", path, json={"recipe": recipe, "base_version": None})
    else:
        response.raise_for_status()
    marker.write_text("seeded\n", encoding="utf-8")
