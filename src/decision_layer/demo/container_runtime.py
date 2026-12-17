"""Materialize the installed release for a local Linux app and isolated worker."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import distribution
from importlib.resources import files
import os
from pathlib import Path
import re
import secrets
import shlex
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

from packaging.requirements import Requirement

from ..i18n import configured_locale


TOKEN_PATH = ".decision-layer/mcp-token"
_STATE = ".decision-layer/runtime"
_RUNTIME_ASSETS = ("Dockerfile", "compose.yaml")
_WORKER_REQUIREMENTS = {"numpy", "pandas", "scikit-learn", "statsmodels"}
_IMAGE_ID = re.compile(r"sha256:[a-f0-9]{64}")


def docker_output(*arguments: str) -> str:
    try:
        result = subprocess.run(
            ["docker", *arguments],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(
            "Start a local Docker engine with Compose v2 before running the demo."
        ) from exc
    return result.stdout.strip()


@dataclass(frozen=True)
class LocalEngine:
    context: str
    socket: str

    @classmethod
    def discover(cls) -> LocalEngine:
        context = docker_output("context", "show")
        endpoint = docker_output(
            "context",
            "inspect",
            context,
            "--format",
            "{{.Endpoints.docker.Host}}",
        )
        if os.environ.get("DOCKER_HOST") and not os.environ.get("DOCKER_CONTEXT"):
            if os.environ["DOCKER_HOST"] != endpoint:
                raise ValueError(
                    "Use a local Docker context for the demo rather than DOCKER_HOST."
                )
        if not endpoint.startswith("unix:///"):
            raise ValueError(
                "Use a local Docker context with a Unix socket for the demo."
            )
        # Docker Desktop's engine runs in Linux. Its own socket is the bind source,
        # while the macOS socket is the desktop client's proxy.
        socket = (
            "/var/run/docker.sock"
            if sys.platform == "darwin"
            else endpoint.removeprefix("unix://")
        )
        engine = cls(context, socket)
        docker_output("--context", context, "compose", "version")
        if (
            docker_output("--context", context, "info", "--format", "{{.OSType}}")
            != "linux"
        ):
            raise ValueError(
                "The demo requires the local Docker engine to run Linux containers."
            )
        return engine


def _package_files(package):
    for entry in sorted(package.iterdir(), key=lambda item: item.name):
        if entry.name in {"__pycache__", ".git", ".DS_Store"} or entry.name.endswith(
            (".pyc", ".pyo")
        ):
            continue
        if isinstance(entry, Path) and entry.is_symlink():
            raise ValueError("A packaged demo runtime asset cannot be a symlink.")
        if entry.is_dir():
            for relative, data in _package_files(entry):
                yield Path(entry.name) / relative, data
        elif entry.is_file():
            yield Path(entry.name), entry.read_bytes()


def _requirements() -> tuple[bytes, bytes]:
    runtime = []
    worker = []
    for specification in distribution("decision-layer").requires or []:
        requirement = Requirement(specification)
        if requirement.marker and not requirement.marker.evaluate({"extra": ""}):
            continue
        runtime.append(specification)
        if requirement.name.lower() in _WORKER_REQUIREMENTS:
            worker.append(specification)
    if not runtime or len(worker) != len(_WORKER_REQUIREMENTS):
        raise ValueError(
            "The installed release does not describe the demo runtime dependencies."
        )
    return ("\n".join(runtime) + "\n").encode(), ("\n".join(worker) + "\n").encode()


def prepare_context(root: Path) -> Path:
    state = root / _STATE
    if state.is_symlink() or not state.resolve().is_relative_to(root):
        raise ValueError("The demo runtime must stay in its project directory.")
    state.mkdir(exist_ok=True)
    assets = files("decision_layer.demo").joinpath("assets/runtime")
    contents = {
        Path(name): assets.joinpath(name).read_bytes() for name in _RUNTIME_ASSETS
    }
    requirements, worker = _requirements()
    contents.update(
        {
            Path("requirements.txt"): requirements,
            Path("worker-requirements.txt"): worker,
        }
    )
    for relative, data in _package_files(files("decision_layer")):
        contents[Path("decision_layer") / relative] = data

    digest = sha256()
    for relative, data in sorted(contents.items()):
        digest.update(relative.as_posix().encode() + b"\x00")
        digest.update(sha256(data).digest())
    context = state / digest.hexdigest()[:20]
    if context.is_symlink():
        raise ValueError("The demo build context cannot be a symlink.")
    if context.is_dir():
        actual = {
            entry.relative_to(context)
            for entry in context.rglob("*")
            if entry.is_file() or entry.is_symlink()
        }
        if actual != contents.keys():
            raise ValueError(
                "The demo runtime assets were modified. Start the demo in a clean folder."
            )
        for relative, data in contents.items():
            entry = context / relative
            if (
                entry.is_symlink()
                or not entry.resolve().is_relative_to(context)
                or entry.read_bytes() != data
            ):
                raise ValueError(
                    "The demo runtime assets were modified. Start the demo in a clean folder."
                )
        return context

    with TemporaryDirectory(dir=state, prefix=".prepare-") as work:
        prepared = Path(work) / "package"
        for relative, data in contents.items():
            destination = prepared / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
        prepared.rename(context)
    return context


def prepare_mcp_token(root: Path) -> Path:
    path = root / TOKEN_PATH
    try:
        descriptor = os.open(
            path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
        )
    except FileExistsError:
        existing = path.lstat()
        if (
            not stat.S_ISREG(existing.st_mode)
            or existing.st_uid != os.getuid()
            or existing.st_mode & 0o077
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}\n", path.read_text())
        ):
            raise ValueError("The demo MCP token must be a user-owned, private file.")
    else:
        with os.fdopen(descriptor, "w", encoding="utf-8") as token:
            token.write(secrets.token_urlsafe(32) + "\n")
    return path


@dataclass
class ContainerRuntime:
    root: Path
    engine: LocalEngine
    context: Path
    web_port: int
    worker_image: str = ""

    def environment(self, instance: str) -> dict[str, str]:
        uid, gid = os.getuid(), os.getgid()
        if not uid or not gid:
            raise ValueError("Run the demo from a non-root local account.")
        return dict(
            DL_DEMO_ROOT=str(self.root),
            DL_DEMO_RUNTIME_CONTEXT=str(self.context),
            DL_DEMO_RUNTIME_ID=self.context.name,
            DL_DEMO_WORKER_IMAGE=self.worker_image,
            DL_DEMO_ENGINE_SOCKET=self.engine.socket,
            DL_DEMO_UID=str(uid),
            DL_DEMO_GID=str(gid),
            DL_DEMO_WEB_PORT=str(self.web_port),
            DL_DEMO_INSTANCE=instance,
            DL_DEMO_LOCALE=configured_locale(),
        )

    def pin_worker(self) -> None:
        image = docker_output(
            "--context",
            self.engine.context,
            "image",
            "inspect",
            f"decision-layer-demo-worker:{self.context.name}",
            "--format",
            "{{.Id}}",
        )
        if not _IMAGE_ID.fullmatch(image):
            raise ValueError("Docker returned an invalid worker image identity.")
        self.worker_image = image

    def mcp_command(self, token: Path) -> str:
        env = [
            "env",
            f"DL_API_URL=http://127.0.0.1:{self.web_port}",
            f"DL_LOCAL_MCP_TOKEN_FILE={token}",
            f"DL_LOCALE={configured_locale()}",
            str(Path(sys.executable).parent / "decision-layer-mcp"),
        ]
        return shlex.join(env)
