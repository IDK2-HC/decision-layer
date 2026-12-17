"""Prepare sample resources, start data services, then serve the installed console."""

from __future__ import annotations

from hashlib import sha256
from importlib.resources import files
import json
import os
import re
from pathlib import Path
import socket
import subprocess

import httpx

from ..i18n import _
from ..project import Project
from ..project_scaffold import init_project
from . import campaign_tutorial
from .container_runtime import (
    ContainerRuntime,
    LocalEngine,
    prepare_context,
    prepare_mcp_token,
)

MARKER = ".decision-layer-demo.json"
OWNER = {"format": 1, "owner": "decision-layer-demo"}
DATASET = "complete-journey"
DATASET_FILE = ".decision-layer/demo-dataset.json"
JOURNEY_ASSETS = tuple(
    "journey/" + str(path.relative_to(Path(__file__).parent / "assets/journey"))
    for path in sorted((Path(__file__).parent / "assets/journey").rglob("*"))
    if path.is_file() and path.suffix in {".py", ".sql", ".yml", ".md", ".cjs"}
)
DEMO_DIR = ".decision-layer/demo"
ASSETS = (
    f"{DEMO_DIR}/compose.yaml",
    f"{DEMO_DIR}/NOTICE.md",
    *(
        f"{DEMO_DIR}/{path.removeprefix('journey/')}"
        for path in JOURNEY_ASSETS
        if path.startswith("journey/cube/")
    ),
)
LEGACY_ASSETS = ("seed.sql", "cube/model/sales.yml", "cube/healthcheck.cjs")


def compose_file(root: Path) -> Path:
    managed = root / DEMO_DIR / "compose.yaml"
    return managed if managed.is_file() else root / "compose.yaml"


def _asset_pairs(project, selected_dataset):
    if project.config.config_version == 1:
        if selected_dataset == DATASET:
            return [
                ("compose.yaml", "journey-compose-v1.yaml"),
                *((path, path) for path in JOURNEY_ASSETS),
            ]
        return [
            ("compose.yaml", "legacy-compose.yaml"),
            *((path, path) for path in LEGACY_ASSETS),
        ]
    if selected_dataset == DATASET:
        return [
            (ASSETS[0], "compose.yaml"),
            (ASSETS[1], "journey/NOTICE.md"),
            *(
                (path, "journey/" + path.removeprefix(DEMO_DIR + "/"))
                for path in ASSETS[2:]
            ),
        ]
    return [
        (f"{DEMO_DIR}/compose.yaml", "legacy-compose.yaml"),
        *((f"{DEMO_DIR}/{path}", path) for path in LEGACY_ASSETS),
    ]


def dataset(root: Path) -> str:
    path = root / DATASET_FILE
    if path.exists():
        value = json.loads(path.read_text())["dataset"]
        if value not in {DATASET, "synthetic"}:
            raise ValueError(f"Unknown demo dataset: {value}")
        return value
    # A marked pre-existing demo owns its original volume and semantic refs.
    return "synthetic" if (root / MARKER).exists() else DATASET


def demo_directory(directory=None) -> Path:
    if directory is not None:
        return Path(directory).expanduser().resolve()
    current = Path.cwd().resolve()
    # A command from inside a demo keeps using that same project.
    for candidate in (current, *current.parents):
        marker = candidate / MARKER
        if marker.exists() or marker.is_symlink():
            return candidate
    if all(entry.name == ".venv" for entry in current.iterdir()):
        return current
    # Never initialize over unrelated files in a populated working directory.
    return current / "decision-layer-demo"


def require_managed(root: Path) -> None:
    marker = root / MARKER
    try:
        owned = json.loads(marker.read_text()) == OWNER
    except (OSError, ValueError):
        owned = False
    if not owned:
        raise ValueError(
            f"Not a Decision Layer demo directory: {root}. Choose an empty --directory; existing files were preserved."
        )


def prepare(root: Path) -> Project:
    root = root.resolve()
    selected_dataset = dataset(root)
    fresh = not root.exists() or all(entry.name == ".venv" for entry in root.iterdir())
    if not fresh:
        require_managed(root)
        project = Project.find(root)
        from .upgrade import upgrade_empty_demo

        project = upgrade_empty_demo(project)
    else:
        project = init_project(root)
        (root / MARKER).write_text(json.dumps(OWNER) + "\n")
    state = root / ".decision-layer"
    if state.is_symlink() or not state.resolve().is_relative_to(root):
        raise ValueError("Sample state must stay inside its directory.")
    state.mkdir(exist_ok=True)
    for relative in (
        DATASET_FILE,
        ".decision-layer/demo.json",
        ".decision-layer/evidence.json",
        ".decision-layer/source-reference.json",
        ".decision-layer/source",
        "data",
    ):
        path = root / relative
        if path.is_symlink():
            raise ValueError(f"Sample path must stay inside its directory: {path}")
    assets = files("decision_layer.demo").joinpath("assets")
    from .upgrade import upgrade_stock_layout, upgrade_stock_python_starters

    project = upgrade_stock_layout(
        project, assets, _asset_pairs(project, selected_dataset)
    )
    if not fresh:
        upgrade_stock_python_starters(project, assets)
    # Persist the choice before copying assets so an interrupted first preparation
    # cannot be mistaken for a legacy project on the next start.
    dataset_file = root / DATASET_FILE
    tutorial = fresh or (
        dataset_file.is_file()
        and json.loads(dataset_file.read_text()).get("tutorial", False)
    )
    dataset_file.write_text(
        json.dumps({"dataset": selected_dataset, "tutorial": tutorial}) + "\n"
    )
    if (
        tutorial
        and selected_dataset == DATASET
        and not campaign_tutorial.installed(project)
    ):
        campaign_tutorial.install(project)
    for relative, source in _asset_pairs(project, selected_dataset):
        destination = root / relative
        # These paths are managed sample files, never arbitrary user symlink targets.
        if destination.is_symlink() or not destination.resolve().is_relative_to(root):
            raise ValueError(
                f"Sample path must stay inside its directory: {destination}"
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(assets.joinpath(source).read_bytes())
    return project


def require_docker() -> LocalEngine:
    return LocalEngine.discover()


def compose(
    root: Path,
    cube_port: int,
    *args,
    check=True,
    engine: LocalEngine | None = None,
    containers: ContainerRuntime | None = None,
):
    root = root.resolve()
    project = "decision-layer-demo-" + sha256(str(root).encode()).hexdigest()[:12]
    engine = containers.engine if containers else engine
    overlay = ["--file", str(containers.context / "compose.yaml")] if containers else []
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("DL_", "CUBE_", "ANALYTICA_", "COMPOSE_"))
    }
    environment["DL_DEMO_CUBE_PORT"] = str(cube_port)
    if containers:
        environment.update(
            containers.environment(
                "journey" if dataset(root) == DATASET else "quickstart"
            )
        )
    result = subprocess.run(
        [
            "docker",
            *(["--context", engine.context] if engine else []),
            "compose",
            "--env-file",
            os.devnull,
            "--project-name",
            project,
            "--file",
            str(compose_file(root)),
            *overlay,
            "--project-directory",
            str(compose_file(root).parent),
            *args,
        ],
        cwd=root,
        env=environment,
        text=True,
    )
    if check and result.returncode:
        raise ValueError(
            f"Sample services could not {' '.join(args)}. Check Docker and port {cube_port}; use --cube-port to choose another port. Data remains in {root}."
        )
    return result


def prepare_data(root: Path, cube_port: int, containers: ContainerRuntime) -> None:
    """Load and independently verify the full archive before Cube starts."""
    compose(
        root,
        cube_port,
        "up",
        "--detach",
        "--wait",
        "--wait-timeout",
        "300",
        "postgres",
        containers=containers,
    )
    compose(
        root,
        cube_port,
        "run",
        "--rm",
        "--no-deps",
        "--entrypoint",
        "python",
        "app",
        "-c",
        "from decision_layer.demo.runtime import load_data; load_data()",
        containers=containers,
    )


def load_data(root=Path("/project")) -> None:
    """Run within the demo Compose network before its Cube and app start."""
    from .assets.journey.load import load
    from .assets.journey.verify import verify

    database_url = "postgresql://demo_loader:local-example-only@postgres:5432/journey"
    load(
        database_url,
        cache=root / ".decision-layer/source",
        supplied=root / "data" / "complete-journey.zip",
    )
    reference = verify(database_url)
    (root / ".decision-layer/source-reference.json").write_text(
        json.dumps(reference, indent=2) + "\n"
    )
    print(
        f"Verified all 8 tables: {reference['households']:,} households, {reference['tables']['transaction_data']:,} transaction lines.",
        flush=True,
    )


def check_api(client) -> None:
    response = client.get("/project", timeout=10)
    if not response.is_success or response.json().get("path") != "/project":
        raise ValueError("The demo Web console is not ready.")


def verify_console(root=Path("/project")) -> None:
    """Check the packaged console and compile the tutorial from inside the app."""
    import asyncio

    from ..methods.isolation import ensure_isolation_ready

    asyncio.run(ensure_isolation_ready())
    project = Project.find(root)
    with httpx.Client(
        base_url="http://127.0.0.1:8000/api", timeout=30, trust_env=False
    ) as client:
        check_api(client)
        if campaign_tutorial.installed(project):
            campaign_tutorial.seed_recipe(client, project)


def _port(value) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 65535:
        raise ValueError("Ports must be integers between 1 and 65535.")
    return value


def run_demo(action="start", *, directory=None, port=None, cube_port=None) -> int:
    root = demo_directory(directory)
    if action == "stop":
        require_managed(root)
    config_path = root / ".decision-layer" / "demo.json"
    saved = json.loads(config_path.read_text()) if config_path.exists() else {}
    port = _port(port if port is not None else saved.get("port", 8000))
    cube_port = _port(
        cube_port if cube_port is not None else saved.get("cube_port", 4100)
    )
    if port == cube_port:
        raise ValueError("The Web/API port and Cube port must be different.")
    engine = require_docker()
    if action == "stop":
        context_id = saved.get("runtime")
        containers = None
        if isinstance(context_id, str) and re.fullmatch(r"[a-f0-9]{20}", context_id):
            context = root / ".decision-layer" / "runtime" / context_id
            if (context / "compose.yaml").is_file():
                containers = ContainerRuntime(root, engine, context, port)
        compose(root, cube_port, "stop", engine=engine, containers=containers)
        print(_("Sample containers stopped. Data and Runs remain in {root}.", root=root))
        return 0

    if not files("decision_layer").joinpath("static/index.html").is_file():
        raise ValueError(
            "Admin UI is missing. Install the released package or build the console before running the demo."
        )
    try:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))
    except OSError as exc:
        raise ValueError(
            f"Port {port} is unavailable. Run decision-layer demo --port <available-port>."
        ) from exc
    project = prepare(root)
    token = prepare_mcp_token(root)
    containers = ContainerRuntime(root, engine, prepare_context(root), port)
    config_path.write_text(
        json.dumps(
            {"port": port, "cube_port": cube_port, "runtime": containers.context.name},
            indent=2,
        )
        + "\n"
    )
    print(
        _("Sample project: {root}", root=root),
        _("Methods: {path}", path=project.methods_dir),
        _("Preparing PostgreSQL and Cube. First startup downloads Docker images and sample data."),
        sep="\n",
        flush=True,
    )
    try:
        compose(
            root, cube_port, "build", "worker", "broker", "app", containers=containers
        )
        containers.pin_worker()
        if dataset(root) == DATASET:
            prepare_data(root, cube_port, containers)
        compose(
            root,
            cube_port,
            "up",
            "--detach",
            "--wait",
            "--wait-timeout",
            "300",
            "cube",
            "broker",
            "app",
            containers=containers,
        )
        compose(
            root,
            cube_port,
            "exec",
            "-T",
            "app",
            "python",
            "-c",
            "from decision_layer.demo.runtime import verify_console; verify_console()",
            containers=containers,
        )
        print(
            "",
            _("Web: {url}", url=f"http://127.0.0.1:{port}/ui/recipes"),
            _("Runs: {url}", url=f"http://127.0.0.1:{port}/ui/runs"),
            _("MCP for your agent: {command}", command=containers.mcp_command(token)),
            _("Connect your agent and ask it to run the campaign comparison tutorial."),
            _("Press Ctrl+C to stop sample containers. Data and Runs are kept."),
            sep="\n",
            flush=True,
        )
        result = compose(
            root, cube_port, "wait", "app", check=False, containers=containers
        )
        if result.returncode:
            compose(
                root,
                cube_port,
                "logs",
                "--tail",
                "40",
                "app",
                "broker",
                check=False,
                containers=containers,
            )
        return result.returncode
    except KeyboardInterrupt:
        return 0
    except (httpx.HTTPError, RuntimeError) as exc:
        raise ValueError(
            f"Sample services could not start: {exc}. Data and Runs remain in {root}."
        ) from exc
    finally:
        compose(root, cube_port, "stop", check=False, containers=containers)
