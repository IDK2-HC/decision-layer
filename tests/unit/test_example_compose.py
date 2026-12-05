"""Check example isolation without starting containers or downloading data."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest


EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "complete-journey"


def compose_config(*args: str) -> dict:
    if not shutil.which("docker"):
        pytest.skip("Docker Compose is required to render example configuration")
    result = subprocess.run(
        ["docker", "compose", *args, "config", "--format", "json"],
        cwd=EXAMPLE,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(result.stdout)


def test_local_example_uses_cube_and_preserves_state():
    cube = compose_config()
    assert cube["name"] == "decision-layer-cube"
    assert set(cube["services"]) == {"postgres", "import", "cube", "api", "web"}
    api = cube["services"]["api"]
    token = "/run/dl/mcp-token"
    assert api["environment"]["DL_SOURCE_PROVIDER"] == "cube"
    assert api["environment"]["DL_LOCAL_MCP_TOKEN_FILE"] == token
    assert "decision_layer.console:create_gateway" in api["command"]
    mounts = {mount["target"]: mount for mount in api["volumes"]}
    assert set(mounts) == {"/recipes", "/data", "/opt/decision-layer/examples", token}
    assert mounts[token]["type"] == "bind" and mounts[token]["read_only"] is True
    assert mounts[token].get("bind", {}).get("create_host_path", False) is False
    assert mounts["/opt/decision-layer/examples"]["read_only"] is True
    assert mounts["/data"]["type"] == "volume"
    assert Path(mounts["/recipes"]["source"]).name == "recipes"


def test_documented_project_name_matches_default():
    assert compose_config("-p", "decision-layer-cube")["name"] == "decision-layer-cube"
