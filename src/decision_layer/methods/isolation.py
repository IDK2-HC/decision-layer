"""App-side client for the isolated Python worker. Requires a host runner."""

import asyncio
import os

from ..isolated_protocol import (
    MAX_INPUT_BYTES,
    MAX_OUTPUT_BYTES,
    MAX_TIMEOUT,
    ProtocolError,
    encode,
    read_packet,
    validate_request,
    validate_response,
)
from .context import Refused


MESSAGES = {
    "INVALID_REQUEST": "The selected Python inputs cannot be sent to the isolated worker.",
    "INVALID_SOURCE": "Python source could not be loaded in the isolated worker.",
    "INVALID_SIGNATURE": "Define an analyze function with named table and option arguments.",
    "INVALID_OUTPUT": "The Python result is too large or cannot be represented as a JSON result.",
    "ANALYSIS_FAILED": "The isolated Python analysis ended with an error.",
    "UNAVAILABLE": "The isolated Python worker is unavailable. The calculation was not started.",
    "BUSY": "All isolated Python workers are busy. Try the calculation again.",
    "TIMEOUT": "The isolated Python analysis exceeded the execution deadline.",
    "RESOURCE_LIMIT": "The isolated Python analysis reached a resource limit.",
    "WORKER_FAILED": "The isolated Python worker stopped before producing a valid result.",
}


def _refuse(code):
    raise Refused(MESSAGES[code])


async def execute_isolated(source: str, tables: dict, options: dict, *, check: bool = False,
                           timeout: float = MAX_TIMEOUT) -> dict:
    """Send reviewed source and bounded data to a runner with no engine credentials."""
    address = os.environ.get("DL_ISOLATION_SOCKET")
    if not address:
        _refuse("UNAVAILABLE")
    if timeout <= 0:
        _refuse("TIMEOUT")
    mode = "check" if check else "run"
    request = {"source": source, "tables": tables, "options": options, "mode": mode,
               "timeout": min(timeout, 15.0 if check else MAX_TIMEOUT)}
    try:
        validate_request(request)
        packet = encode(request, MAX_INPUT_BYTES)
    except (ValueError, UnicodeError):
        _refuse("INVALID_REQUEST")

    try:
        async with asyncio.timeout(request["timeout"] + 3):
            reader, writer = await asyncio.open_unix_connection(address)
            try:
                writer.write(packet)
                await writer.drain()
                response = await read_packet(reader, MAX_OUTPUT_BYTES)
                validate_response(response, mode)
            finally:
                writer.close()
    except TimeoutError:
        _refuse("TIMEOUT")
    except OSError:
        _refuse("UNAVAILABLE")
    except (ProtocolError, asyncio.IncompleteReadError):
        _refuse("WORKER_FAILED")

    if not response.pop("ok"):
        _refuse(response["code"])
    return response



async def ensure_isolation_ready() -> None:
    """Check the same pinned worker before retrieving any analysis data."""
    await execute_isolated(
        "def analyze(data): return None",
        {},
        {},
        check=True,
        timeout=15,
    )
