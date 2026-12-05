"""Check the installed distribution without importing from the source checkout."""

import asyncio
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib

import decision_layer
from decision_layer.demo.runtime import ASSETS, MARKER, OWNER, compose_file, prepare
from decision_layer.project_scaffold import init_project


assert (
    Path(decision_layer.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
)
print(
    "Installed:", importlib.metadata.version("decision-layer"), decision_layer.__file__
)
distribution = importlib.metadata.distribution("decision-layer")
license_files = [
    file
    for file in distribution.files
    if str(file).endswith(".dist-info/licenses/THIRD_PARTY_NOTICES.txt")
]
assert len(license_files) == 1, "The installed wheel must include third-party notices"
notices = distribution.locate_file(license_files[0]).read_text()
static_notices = Path(decision_layer.__file__).parent / "static/THIRD_PARTY_NOTICES.txt"
assert static_notices.read_text() == notices
assert "react@" in notices and "react-dom@" in notices
assert "Permission is hereby granted" in notices and "Meta Platforms" in notices
cli = Path(sys.executable).parent / "decision-layer"


def run(*args, cwd):
    return subprocess.check_output([str(cli), *args], cwd=cwd, text=True)


with tempfile.TemporaryDirectory(prefix="decision-layer-install-") as folder:
    root = Path(folder)
    assert "demo" in run("--help", cwd=root)
    assert "--cube-port" in run("demo", "--help", cwd=root)
    sample = prepare(root / "sample")
    assert all((sample.root / name).is_file() for name in ASSETS)
    assert "cubejs/cube:" in compose_file(sample.root).read_text()
    # Model a pre-tutorial installation that has no project-owned Methods.
    legacy = init_project(root / "legacy", empty=True)
    (legacy.root / MARKER).write_text(json.dumps(OWNER))
    (legacy.root / "decision-layer.yaml").write_text(
        f"config_version: 2\nname: {legacy.config.name}\n"
    )
    history = legacy.root / ".decision-layer"
    history.mkdir()
    saved_run = history / "preserved-run.txt"
    saved_run.write_text("keep execution evidence")
    upgraded = prepare(legacy.root)
    assert not upgraded.config.include_builtin_methods
    assert all(
        (upgraded.methods_dir / kind / "method.py").is_file()
        for kind in ("ols", "matching")
    )
    assert saved_run.read_text() == "keep execution evidence"
    run("init", "qa_team", "--with-example-methods", cwd=root)
    project = root / "qa_team"
    metadata = tomllib.loads((project / "pyproject.toml").read_text())
    assert metadata["project"]["dependencies"] == [
        f"decision-layer=={importlib.metadata.version('decision-layer')}"
    ]
    for definition in (
        "metric_lookup/SKILL.md",
        "drilldown/SKILL.md",
        "ols/method.py",
        "matching/method.py",
    ):
        assert (project / "methods" / definition).is_file()
    print(run("test", cwd=project))
    initial = json.loads(run("list", "--json", cwd=project))
    assert len(initial) == 4
    assert all(
        item["version"] == ("2.2.0" if item["implementation"] == "skill" else "2.1.0")
        for item in initial
    )
    for directory in ("metric_lookup", "drilldown"):
        content = (project / "methods" / directory / "SKILL.md").read_text()
        assert "version: 2.2.0" in content
        assert "\nroles:" not in content and "\nparameters:" not in content
    assert all(
        Path(item["source"]).resolve().is_relative_to(project.resolve())
        for item in initial
    )
    run("new", "python", "rank", cwd=project)
    run("new", "skill", "review", cwd=project)
    print(run("check", cwd=project))
    methods = json.loads(run("list", "--json", cwd=project))
    assert {"qa_team.rank", "qa_team.review"} <= {item["name"] for item in methods}
    run("new", "recipe", "review", "--metric", "cube://qa/sales/revenue", cwd=project)
    print(run("check", cwd=project))
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import pandas as pd
from methods.rank.method import analyze
from decision_layer.console import create_console
from decision_layer.settings import Settings
from fastapi.testclient import TestClient
from pathlib import Path
result = analyze(pd.DataFrame({'group': ['A', 'B', 'C'], 'value': [30, 20, 20]}))
assert result['rank'].tolist() == [1.0, 2.0, 2.0]
with TestClient(create_console(Settings(project_dir=str(Path.cwd()), database_url='memory',
        allow_service_credentials=True, cube_api_secret='distribution-qa-secret-at-least-32-characters')),
        base_url='http://localhost') as client:
    assert client.get('/ui/methods/qa_team.rank').status_code == 200
    assert 'text/html' in client.get('/ui/').headers['content-type']
    response = client.get('/ui/THIRD_PARTY_NOTICES.txt')
    assert response.status_code == 200
    assert 'react@' in response.text and 'Permission is hereby granted' in response.text
    response = client.get('/api/methods/qa_team.rank')
    assert response.status_code == 200, response.text
    response = client.get('/api/methods/analysis.drilldown/source')
    assert response.status_code == 200, response.text
    skill = response.json()
    assert skill['version'] == '2.2.0'
    assert 'roles:' not in skill['content']
    import re
    html = client.get('/ui/methods/analysis.drilldown').text
    bundle_path = re.search(r'<script[^>]+src="([^"]+)"', html)[1]
    bundle = client.get(bundle_path).text
    assert 'SKILL.md' in bundle and 'Edit in AI' in bundle, 'The packaged UI must include the source view and Agent handoff'
print('Installed CLI, calculation and API discovery passed')
""",
        ],
        cwd=project,
        check=True,
    )

from smoke_mcp import verify_mcp

asyncio.run(verify_mcp())
