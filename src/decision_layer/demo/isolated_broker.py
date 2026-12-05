"""Run one fixed, constrained Docker analysis per authenticated app request.

Run this Linux service separately from the application. The only exposed operation executes
the fixed worker from a pinned image. The app mounts this service's Unix socket.
"""

import argparse
import asyncio
import fcntl
import logging
import json
import os
import re
import socket
import stat
import struct
from pathlib import Path
from uuid import uuid4

from decision_layer.isolated_protocol import (
    MAX_INPUT_BYTES,
    MAX_OUTPUT_BYTES,
    MAX_TIMEOUT,
    ProtocolError,
    encode,
    failure,
    read_packet,
    validate_request,
    validate_response,
)


LOGGER = logging.getLogger("decision-layer-isolation")
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}\Z")
DOCKER = "/usr/local/bin/docker"
ENGINE = (DOCKER, "--host=unix:///var/run/docker.sock")
HANDSHAKE_TIMEOUT = 5
CLEANUP_TIMEOUT = 8


def worker_command(image, name, timeout=MAX_TIMEOUT):
    if not IMAGE_ID.fullmatch(image):
        raise ValueError("Use the local immutable Docker image ID")
    if not 0 < timeout <= MAX_TIMEOUT:
        raise ValueError("Invalid worker timeout")
    return [
        *ENGINE,
        "run",
        "--rm",
        "--interactive",
        "--pull=never",
        "--name",
        name,
        "--label",
        "io.decision-layer.isolated-worker=true",
        "--network=none",
        "--ipc=none",
        "--user=10001:10001",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,noexec,size=32m,mode=1777",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=48",
        "--cpus=1.0",
        "--memory=512m",
        "--memory-swap=512m",
        "--ulimit",
        "nofile=64:64",
        "--ulimit",
        "core=0:0",
        "--log-driver=none",
        "--entrypoint=/usr/bin/env",
        image,
        "-i",
        "PATH=/usr/local/bin:/usr/bin:/bin",
        "HOME=/tmp",
        "TMPDIR=/tmp",
        "MPLCONFIGDIR=/tmp",
        "MPLBACKEND=Agg",
        "OMP_NUM_THREADS=1",
        "OPENBLAS_NUM_THREADS=1",
        "MKL_NUM_THREADS=1",
        "/usr/bin/timeout",
        "--kill-after=2s",
        f"{max(timeout, 0.001):.3f}s",
        "/usr/local/bin/python",
        "-I",
        "-B",
        "/usr/local/lib/python3.11/site-packages/decision_layer/methods/isolated_worker.py",
    ]


async def remove_worker(name):
    cleanup = await asyncio.create_subprocess_exec(
        *ENGINE,
        "rm",
        "--force",
        name,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(CLEANUP_TIMEOUT):
            await cleanup.wait()
    except TimeoutError:
        cleanup.kill()
        await cleanup.wait()
        LOGGER.warning("Worker cleanup command timed out for %s", name)


async def stop_worker(process, name):
    if process is not None and process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
    await remove_worker(name)
    if process is not None and process.returncode is None:
        try:
            async with asyncio.timeout(CLEANUP_TIMEOUT):
                await process.wait()
        except TimeoutError:
            LOGGER.warning("Worker Docker client did not exit for %s", name)


async def run_worker(image, request):
    name = f"dl-isolated-{uuid4().hex}"
    process = None
    try:
        async with asyncio.timeout(request["timeout"]):
            process = await asyncio.create_subprocess_exec(
                *worker_command(image, name, request["timeout"]),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            process.stdin.write(encode(request, MAX_INPUT_BYTES))
            await process.stdin.drain()
            process.stdin.close()
            try:
                result = await read_packet(process.stdout, MAX_OUTPUT_BYTES)
                validate_response(result, request["mode"])
                if await process.stdout.read(1):
                    return failure("WORKER_FAILED")
            except asyncio.IncompleteReadError:
                code = await process.wait()
                if code == 124:
                    return failure("TIMEOUT")
                return failure(
                    "RESOURCE_LIMIT" if code in (137, 152) else "WORKER_FAILED"
                )
            if await process.wait() != 0:
                return failure("WORKER_FAILED")
            return result
    except TimeoutError:
        return failure("TIMEOUT")
    except (OSError, ProtocolError):
        return failure("WORKER_FAILED")
    finally:
        if process is None or process.returncode is None or process.returncode != 0:
            await stop_worker(process, name)


def peer_uid(writer):
    peer = writer.get_extra_info("socket")
    return struct.unpack(
        "3i",
        peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")),
    )[1]


class Broker:
    def __init__(self, image, app_uid, workers):
        self.image = image
        self.app_uid = app_uid
        self.slots = asyncio.Semaphore(workers)

    async def route(self, reader):
        if self.slots.locked():
            return failure("BUSY")
        async with self.slots:
            try:
                async with asyncio.timeout(HANDSHAKE_TIMEOUT):
                    request = await read_packet(reader, MAX_INPUT_BYTES)
                    validate_request(request)
            except (TimeoutError, asyncio.IncompleteReadError, ProtocolError):
                return failure("INVALID_REQUEST")
            return await run_worker(self.image, request)

    async def handle(self, reader, writer):
        try:
            if peer_uid(writer) != self.app_uid:
                return
            response = await self.route(reader)
            writer.write(encode(response, MAX_OUTPUT_BYTES))
            async with asyncio.timeout(HANDSHAKE_TIMEOUT):
                await writer.drain()
        except (OSError, ProtocolError, TimeoutError):
            # A disconnected client or a bad packet has no effect on another run.
            pass
        finally:
            writer.close()


async def require_image(image):
    if not IMAGE_ID.fullmatch(image):
        raise ValueError("Use the local immutable Docker image ID")
    process = await asyncio.create_subprocess_exec(
        *ENGINE,
        "image",
        "inspect",
        image,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(HANDSHAKE_TIMEOUT):
            stdout, _stderr = await process.communicate()
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    try:
        (metadata,) = json.loads(stdout)
        safe = metadata["Id"] == image and metadata["Config"].get("Volumes") in (
            None,
            {},
        )
    except (AttributeError, TypeError, ValueError, KeyError):
        safe = False
    if process.returncode or not safe:
        raise ValueError("The pinned worker image must exist and declare no volumes")


async def serve(args):
    address = args.socket
    parent = address.parent
    folder = parent.stat()
    if (
        address != address.absolute()
        or parent.resolve() != parent
        or folder.st_uid != os.geteuid()
        or folder.st_mode & 0o022
    ):
        raise ValueError(
            "The absolute socket directory must be owned by the broker and not group-writable"
        )
    await require_image(args.image)
    descriptor = os.open(
        parent / ".broker.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
    )
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if address.exists() or address.is_symlink():
            old = address.lstat()
            if not stat.S_ISSOCK(old.st_mode) or old.st_uid != os.geteuid():
                raise ValueError("The old socket path is unsafe")
            address.unlink()
        broker = Broker(args.image, args.app_uid, args.workers)
        server = await asyncio.start_unix_server(
            broker.handle, path=str(address), backlog=8
        )
        try:
            os.chown(address, -1, args.socket_gid)
            os.chmod(address, 0o660)
            LOGGER.info("Isolated runner ready on %s", address)
            async with server:
                await server.serve_forever()
        finally:
            server.close()
            await server.wait_closed()
            address.unlink(missing_ok=True)
    finally:
        os.close(descriptor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True, type=Path)
    parser.add_argument("--image", required=True)
    parser.add_argument("--app-uid", required=True, type=int)
    parser.add_argument("--socket-gid", required=True, type=int)
    parser.add_argument("--workers", type=int, default=2, choices=(1, 2, 3, 4))
    args = parser.parse_args()
    if args.app_uid <= 0 or args.socket_gid <= 0:
        parser.error("The app UID and socket GID must be non-root")
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve(args))


if __name__ == "__main__":
    main()
