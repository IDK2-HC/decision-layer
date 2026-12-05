import asyncio
import io
import json

import pytest

from decision_layer.isolated_protocol import (
    HEADER,
    MAX_INPUT_BYTES,
    MAX_OUTPUT_BYTES,
    ProtocolError,
    decode,
    encode,
    read_packet,
    read_worker_input,
)
from decision_layer.demo import isolated_broker as broker
from decision_layer.methods.context import Refused
from decision_layer.methods.isolated_worker import one_job
from decision_layer.methods.isolation import execute_isolated


SOURCE = '''
def analyze(current, previous, multiplier=2):
    import warnings
    warnings.warn("Known sample warning")
    assert previous.empty and previous.columns.tolist() == ["value"]
    return {"rows": current.assign(value=current.value * multiplier),
            "metric": current.attrs["semantic_refs"]["value"]}
'''


def request(source=SOURCE):
    return {
        "source": source,
        "tables": {
            "current": {"rows": [{"value": 3}, {"value": None}], "columns": ["value"],
                        "attrs": {"semantic_refs": {"value": "cube://poc/sales/kg"}}},
            "previous": {"rows": [], "columns": ["value"]},
        },
        "options": {"multiplier": 4}, "mode": "run", "timeout": 10,
    }


def test_check_signatures_and_executes_plain_multi_input_python():
    checked = one_job({**request(), "tables": {}, "options": {}, "mode": "check"})
    assert checked["parameters"] == [
        {"name": "current", "required": True, "has_default": False},
        {"name": "previous", "required": True, "has_default": False},
        {"name": "multiplier", "required": False, "has_default": True, "default": 2},
    ]
    assert one_job(request()) == {
        "ok": True, "result": {"rows": [{"value": 12.0}, {"value": None}], "metric": "cube://poc/sales/kg"},
        "warnings": ["Known sample warning"],
    }


def test_worker_refuses_invalid_entries_and_non_json_results():
    for source, code in [
        ("def analyze(", "INVALID_SOURCE"),
        ("def calculate(): return 1", "INVALID_SIGNATURE"),
        ("def analyze(*args): return 1", "INVALID_SIGNATURE"),
        ("def analyze(current, previous): return 1", "INVALID_SIGNATURE"),
        ("def analyze(current, previous, multiplier): return {1, 2}", "INVALID_OUTPUT"),
        ("def analyze(current, previous, multiplier): return float('inf')", "INVALID_OUTPUT"),
    ]:
        assert one_job(request(source)) == {"ok": False, "code": code}


def test_protocol_enforces_bounds_and_rejects_duplicate_or_nonfinite_json():
    body = request()
    assert read_worker_input(io.BytesIO(encode(body, MAX_INPUT_BYTES)), MAX_INPUT_BYTES) == body
    with pytest.raises(ProtocolError):
        read_worker_input(io.BytesIO(HEADER.pack(MAX_INPUT_BYTES + 1)), MAX_INPUT_BYTES)
    with pytest.raises(ProtocolError):
        decode(b'{"source":1,"source":2}')
    with pytest.raises(ProtocolError):
        decode(b'{"result":NaN}')


async def test_real_worker_subprocess_uses_one_bounded_response():
    import sys

    script = "print('initialization note')\n" + SOURCE
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "decision_layer.methods.isolated_worker",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    output, error = await child.communicate(encode(request(script), MAX_INPUT_BYTES))
    assert child.returncode == 0 and not error
    output = io.BytesIO(output)
    assert read_worker_input(output, MAX_OUTPUT_BYTES)["result"]["rows"][0]["value"] == 12
    assert not output.read()


async def test_client_fails_closed_without_runner(monkeypatch):
    monkeypatch.delenv("DL_ISOLATION_SOCKET", raising=False)
    with pytest.raises(Refused, match="not started"):
        await execute_isolated(SOURCE, {}, {}, check=True)


async def test_client_uses_only_json_over_unix_socket(monkeypatch):
    address = "/run/dl-isolation/verify.sock"
    response_stream = asyncio.StreamReader()
    request_stream = asyncio.StreamReader()

    class Writer:
        def write(self, packet):
            request_stream.feed_data(packet)

        async def drain(self):
            body = await read_packet(request_stream, MAX_INPUT_BYTES)
            response_stream.feed_data(encode(one_job(body), MAX_OUTPUT_BYTES))

        def close(self):
            response_stream.feed_eof()

    async def connect(path):
        assert path == address
        return response_stream, Writer()

    monkeypatch.setenv("DL_ISOLATION_SOCKET", address)
    monkeypatch.setattr(asyncio, "open_unix_connection", connect)
    req = request()
    response = await execute_isolated(SOURCE, req["tables"], req["options"])
    assert response["result"]["rows"] == [{"value": 12.0}, {"value": None}]
    assert "ok" not in response


def test_docker_launch_cannot_be_influenced_by_request():
    image = "sha256:" + "a" * 64
    command = broker.worker_command(image, "dl-test")
    for value in ("--network=none", "--read-only", "--pids-limit=48", "--user=10001:10001",
                  "--cap-drop=ALL", "--security-opt=no-new-privileges", "--memory=512m", "--cpus=1.0",
                  "--pull=never", "--log-driver=none", "-i"):
        assert value in command
    assert not any("docker.sock" in value or value == "--mount" for value in command[command.index("run"):])
    assert command[-1].endswith("/decision_layer/methods/isolated_worker.py")
    with pytest.raises(ValueError):
        broker.worker_command("image:latest", "dl-test")


async def test_broker_accepts_missing_volume_key_but_rejects_declared_volumes(monkeypatch):
    image = "sha256:" + "b" * 64
    image_metadata = {"Id": image, "Config": {}}

    class InspectProcess:
        returncode = 0

        async def communicate(self):
            return json.dumps([image_metadata]).encode(), b""

    async def execute(*args, **kwargs):
        assert args[-3:] == ("image", "inspect", image)
        return InspectProcess()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", execute)
    await broker.require_image(image)
    image_metadata["Config"]["Volumes"] = {"/data": {}}
    with pytest.raises(ValueError, match="declare no volumes"):
        await broker.require_image(image)



async def test_worker_readiness_failure_precedes_data_binding(monkeypatch):
    from decision_layer.methods import plain

    async def unavailable():
        raise Refused("worker unavailable")

    async def should_not_query(*args, **kwargs):
        pytest.fail("The Python worker must be ready before querying data.")

    monkeypatch.setattr(plain, "ensure_isolation_ready", unavailable)
    monkeypatch.setattr(plain, "query_inputs", should_not_query)
    with pytest.raises(Refused, match="worker unavailable"):
        await plain.PlainPythonMethod.__new__(plain.PlainPythonMethod).run(None, {}, {})
