"""Installed starters are editable project definitions, executed by canonical APIs."""

from pathlib import Path
import shutil
from uuid import uuid4

import numpy as np
import pytest
from tests.support.agent import AgentTestClient

from decision_layer.cli import main
from decision_layer.core.models import DatasetSpec, TimeScope
from decision_layer.methods import InvalidBinding, registry
from decision_layer.methods.loading import configured_registry
from decision_layer.project import PROJECT_FILE, Project, ProjectError
from decision_layer.project_scaffold import init_project
from decision_layer.settings import Settings
from decision_layer.testing import FixtureProvider, QueryFixture
from tests.support.methods.cases import BASELINE, DATE, FEB, M, TREAT, UNIT, catalog

EXPECTED = {
    "analysis.metric_lookup",
    "analysis.drilldown",
    "stats.regression_adjustment",
    "stats.binary_matching",
}


@pytest.fixture
def project(tmp_path):
    return init_project(tmp_path / "team", "team_" + uuid4().hex)


def test_default_project_owns_all_discovered_definitions(project):
    target = configured_registry(Settings(project_dir=str(project.root)))
    assert {m.name for m in target.manifests()} == EXPECTED
    for name in EXPECTED:
        method = target.get(name)
        assert method.manifest.version == "2.2.0"
        assert Path(method.definition_path).is_relative_to(project.methods_dir)
        assert Path(method.definition_path).is_file()
        assert target.get(name, method.manifest.version) is method
    assert registry.get("stats.regression_adjustment").manifest.version == "2.2.0"



def test_removing_a_starter_does_not_resurrect_a_package_default(project):
    shutil.rmtree(project.methods_dir / "matching")
    target = configured_registry(Settings(project_dir=str(project.root)))
    assert {m.name for m in target.manifests()} == EXPECTED - {"stats.binary_matching"}
    with pytest.raises(InvalidBinding, match="Unknown method"):
        target.get("stats.binary_matching")
    with pytest.raises(InvalidBinding):
        target.get("stats.binary_matching", "2.1.0")


def test_failed_project_load_preserves_registry(project):
    (project.methods_dir / "ols" / "method.py").write_text("not valid Python syntax !")
    target = registry.copy()
    before = [(m.name, m.version) for m in target.manifests()]
    with pytest.raises(ProjectError):
        project.load(target)
    assert [(m.name, m.version) for m in target.manifests()] == before


def test_legacy_config_keeps_package_defaults(tmp_path):
    from tests.support.projects import legacy_project

    project = legacy_project(tmp_path / "legacy", "legacy_" + uuid4().hex, empty=True)
    (project.root / PROJECT_FILE).write_text(f"name: {project.config.name}\n")
    target = registry.copy()
    Project.find(project.root).load(target)
    assert {m.name for m in target.manifests()} == EXPECTED
    assert target.get("stats.regression_adjustment").manifest.version == "2.2.0"


def test_project_files_survive_reinitialization(project):
    path = project.methods_dir / "ols" / "method.py"
    source = path.read_text() + "\n# Team customization\n"
    path.write_text(source)
    with pytest.raises(ProjectError, match="not empty"):
        init_project(project.root)
    assert path.read_text() == source


def test_generated_calculation_tests_run_without_cube(project, capfd):
    assert main(["test", "--project", str(project.root)]) == 0
    assert "13 passed" in capfd.readouterr().out


@pytest.mark.parametrize(
    ("method", "case", "refusal"),
    [
        ("stats.regression_adjustment", "known", None),
        ("stats.regression_adjustment", "sample", "MINIMUM_ROWS"),
        ("stats.regression_adjustment", "collinear", "COLLINEAR_PREDICTORS"),
        ("stats.binary_matching", "known", None),
        ("stats.binary_matching", "group_size", "INSUFFICIENT_GROUP_SIZE"),
        ("stats.binary_matching", "overlap", "INSUFFICIENT_OVERLAP"),
        ("stats.binary_matching", "balance", "COVARIATE_IMBALANCE"),
    ],
)
async def test_starter_executes_through_mcp_rest_and_isolated_worker(
    project, tmp_path, monkeypatch, isolated_plain, method, case, refusal
):
    from decision_layer.api.app import create_app
    from decision_layer.mcp import server

    x = np.tile(np.linspace(-1, 1, 100), 2)
    treatment = np.repeat([0, 1], 100)
    outcome = 3 * x + 2 * treatment
    selected = range(200)
    if case == "sample":
        selected = range(50)
    elif case == "collinear":
        x = treatment
    elif case == "group_size":
        selected = range(129)
    elif case == "overlap":
        x = x + 1000 * treatment
    elif case == "balance":
        x = np.concatenate([np.linspace(-1, 1, 100), np.linspace(-0.5, 1.5, 100)])
    rows = [[float(outcome[i]), int(treatment[i]), float(x[i]), str(i)] for i in selected]
    query = DatasetSpec(
        grain="entity",
        measures=[M],
        dimensions=[TREAT, BASELINE],
        entity=UNIT,
        time=TimeScope(dimension=DATE, date_range=FEB),
        limit_rows=50001,
    )
    provider = FixtureProvider(catalog(), [QueryFixture(query, rows)])
    settings = Settings(
        project_dir=str(project.root),
        database_url="memory",
        allow_service_credentials=True,
        cube_api_secret="test-secret-at-least-32-characters",
        cube_service_groups=("ecommerce",),
        recipes_dir=str(tmp_path / "recipes"),
    )
    with AgentTestClient(create_app(settings, provider)) as client:

        async def call(verb, path, **kwargs):
            response = client.request(verb, path, **kwargs)
            assert response.status_code == 200, response.text
            return response.json()

        monkeypatch.setattr(server, "_call", call)
        monkeypatch.setattr(server, "METHODS", set())
        methods = (await server.list_methods())["methods"]
        assert {item["name"] for item in methods} == EXPECTED
        manifest = await server.get_method(method)
        assert manifest["version"] == "2.2.0"
        assert "entity_id" in manifest["roles"]
        run = client.post(
            "/runs",
            json={
                "question": "Compare the observed groups",
                "scope": {"date_range": list(FEB), "time_dimension": DATE},
            },
        ).json()
        result = await server.run_step(
            run["id"],
            method,
            bindings={
                "entity_id": UNIT,
                "outcome": M,
                "treatment": TREAT,
                "confounders": [BASELINE],
            },
            params={},
            purpose="Apply the registered calculation",
            goal_ids=[],
        )
        saved = client.get(f"/runs/{run['id']}").json()["steps"][0]
        if refusal:
            assert result["status"] == "refused", result
            assert not saved["result"]["provides"]
            assert any(check["code"] == refusal and check["status"] == "fail"
                       for check in saved["result"]["validation"]), saved["result"]
        else:
            assert result["status"] == "success", result
            assert saved["result"]["primary"]["data"]["value"] == pytest.approx(2)
            assert saved["result"]["primary"]["data"]["causal_claim"] == "not_established"
            expected = ["matched_comparison"] if method == "stats.binary_matching" else []
            assert saved["result"]["provides"] == expected
        assert saved["code"]["available"]
        files = {file["name"]: file["content"] for file in saved["code"]["files"]}
        assert "def analyze(data):" in files["method.py"] and "version: 2.2.0" in files["SKILL.md"]
        assert saved["result"]["provenance"]["method"].endswith("@2.2.0")
        assert len(provider.calls) == 1


def test_init_uses_a_folder_containing_only_a_virtual_environment(tmp_path):
    from decision_layer.project_scaffold import init_project

    environment = tmp_path / ".venv"
    environment.mkdir()
    marker = environment / "keep.txt"
    marker.write_text("keep environment")
    project = init_project(tmp_path, "local_team")
    assert (project.methods_dir / "ols" / "method.py").is_file()
    assert marker.read_text() == "keep environment"


async def test_managed_registration_preserves_project_table_contract(project, tmp_path, isolated_plain):
    from decision_layer.methods.assets import MethodAssets, DraftRequest
    from decision_layer.methods.source import capture_source
    target = configured_registry(Settings(project_dir=str(project.root)))
    name = "stats.regression_adjustment"
    source = capture_source(target.get(name))
    assets = MethodAssets(tmp_path / "assets", target)
    draft = assets.save(name, DraftRequest(base_version="2.2.0", version="2.2.1", content=source.editor_content), "test")
    checked = await assets.check(name, draft["revision"])
    assert checked["validation"]["status"] == "pass", checked
    assert checked["validation"]["manifest"]["data_inputs"]["data"]["entity"] == "entity_id"
    assert checked["validation"]["manifest"]["requires_capabilities"] == ["entity_grain_queries"]
