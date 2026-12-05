"""Render the installed demo's Compose configuration without starting containers."""

from importlib.resources import files
import json
import re
import shutil

import pytest

from decision_layer.demo.container_runtime import ContainerRuntime, LocalEngine
from decision_layer.demo import runtime


def test_packaged_demo_isolates_the_worker_and_preserves_project_state(
    tmp_path, capfd, monkeypatch
):
    if not shutil.which("docker"):
        pytest.skip("Docker Compose is required to render demo configuration")

    root = tmp_path / "demo"
    runtime.prepare(root)
    context = tmp_path / "build-context"
    context.mkdir()
    assets = files("decision_layer.demo") / "assets" / "runtime"
    (context / "compose.yaml").write_bytes((assets / "compose.yaml").read_bytes())
    engine = LocalEngine("default", "/var/run/docker.sock")
    containers = ContainerRuntime(root, engine, context, 18000)
    monkeypatch.setattr("os.getuid", lambda: 1000)
    monkeypatch.setattr("os.getgid", lambda: 1000)
    capfd.readouterr()
    runtime.compose(
        root,
        14100,
        "--profile",
        "build",
        "config",
        "--format",
        "json",
        containers=containers,
    )
    config = json.loads(capfd.readouterr().out)

    assert re.fullmatch(r"decision-layer-demo-[0-9a-f]{12}", config["name"])
    services = config["services"]
    assert set(services) == {"postgres", "cube", "worker", "broker", "app"}
    assert services["worker"]["build"]["target"] == "worker"
    assert services["postgres"]["volumes"][0]["type"] == "volume"
    assert services["broker"]["network_mode"] == "none"
    assert services["broker"]["read_only"] is True
    docker_bind, broker_isolation = services["broker"]["volumes"]
    assert docker_bind["target"] == "/var/run/docker.sock"
    assert docker_bind.get("bind", {}).get("create_host_path", False) is False

    app = services["app"]
    assert (
        app["environment"]["DL_DATABASE_URL"]
        == "sqlite:////project/.decision-layer/runs.db"
    )
    assert app["environment"]["DL_RECIPES_DIR"] == "/project/recipes"
    assert (
        app["environment"]["DL_LOCAL_MCP_TOKEN_FILE"]
        == "/project/.decision-layer/mcp-token"
    )
    assert app["environment"]["DL_ISOLATION_SOCKET"] == "/run/dl-isolation/worker.sock"
    assert app["ports"][0]["host_ip"] == "127.0.0.1"
    mounts = {mount["target"]: mount for mount in app["volumes"]}
    assert set(mounts) == {"/project", "/run/dl-isolation"}
    assert mounts["/project"]["source"] == str(root)
    assert mounts["/run/dl-isolation"]["source"] == broker_isolation["source"]
    assert mounts["/run/dl-isolation"]["read_only"] is True
