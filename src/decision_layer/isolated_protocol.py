"""Small, bounded JSON contract shared by the app, host runner and Python worker."""

import json
import keyword
import math
import re
import struct


HEADER = struct.Struct("!I")
MAX_INPUT_BYTES = 32 * 1024 * 1024
MAX_OUTPUT_BYTES = 16 * 1024 * 1024
MAX_SOURCE_BYTES = 200_000
MAX_TIMEOUT = 120.0
MAX_DEPTH = 40


class ProtocolError(ValueError):
    pass


def scalar_name(name):
    return type(name) is str and name.isidentifier() and not keyword.iskeyword(name)


def json_tree(value, depth=0):
    if depth > MAX_DEPTH:
        raise ProtocolError("JSON nesting exceeds the isolation limit")
    if value is None or type(value) in (str, bool, int):
        return
    if type(value) is float and math.isfinite(value):
        return
    if type(value) is list:
        for child in value:
            json_tree(child, depth + 1)
        return
    if type(value) is dict and all(type(key) is str for key in value):
        for child in value.values():
            json_tree(child, depth + 1)
        return
    raise ProtocolError("The isolation protocol accepts finite JSON values only")


def reject_duplicate_keys(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ProtocolError("Duplicate JSON object key")
        result[name] = value
    return result


def measure_size(value, limit):
    if not 0 < value <= limit:
        raise ProtocolError("Isolation packet exceeds the size limit")
    return value


def encode(value, limit):
    json_tree(value)
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    return HEADER.pack(measure_size(len(payload), limit)) + payload


def decode(payload):
    try:
        value = json.loads(payload.decode("utf-8"), object_pairs_hook=reject_duplicate_keys)
        json_tree(value)
        return value
    except (ValueError, RecursionError) as exc:
        raise ProtocolError("Invalid isolation JSON") from exc


def frame_length(header, limit):
    return measure_size(HEADER.unpack(header)[0], limit)


async def read_packet(reader, limit):
    header = await reader.readexactly(HEADER.size)
    return decode(await reader.readexactly(frame_length(header, limit)))


def read_worker_input(handle, limit):
    header = handle.read(HEADER.size)
    if len(header) != HEADER.size:
        raise ProtocolError("Incomplete isolation packet")
    length = frame_length(header, limit)
    packet = handle.read(length)
    if len(packet) != length:
        raise ProtocolError("Incomplete isolation packet")
    return decode(packet)


def validate_request(value):
    if type(value) is not dict or set(value) != {"source", "tables", "options", "mode", "timeout"}:
        raise ProtocolError("Invalid isolation request")
    source, tables, options, mode, timeout = (value[key] for key in ("source", "tables", "options", "mode", "timeout"))
    try:
        valid_source = type(source) is str and source.strip() and len(source.encode()) <= MAX_SOURCE_BYTES
    except UnicodeError:
        valid_source = False
    if not valid_source:
        raise ProtocolError("Invalid Python source size")
    if mode not in ("check", "run") or type(timeout) not in (int, float) or not 0 < timeout <= MAX_TIMEOUT:
        raise ProtocolError("Invalid isolation mode or timeout")
    if type(tables) is not dict or type(options) is not dict or tables.keys() & options.keys():
        raise ProtocolError("Table and option arguments must be distinct named inputs")
    if not all(scalar_name(name) for name in (*tables, *options)):
        raise ProtocolError("Python arguments need valid names")
    if mode == "check" and (tables or options or timeout > 15):
        raise ProtocolError("Registration checks use no data and a bounded timeout")
    for table in tables.values():
        if type(table) is list:
            rows = table
        elif type(table) is dict and set(table) <= {"rows", "columns", "attrs"} and "rows" in table:
            rows, columns, attrs = table["rows"], table.get("columns"), table.get("attrs", {})
            if columns is not None and (type(columns) is not list or not all(type(c) is str for c in columns)
                                        or len(set(columns)) != len(columns)):
                raise ProtocolError("Table columns must be distinct strings")
            if type(attrs) is not dict:
                raise ProtocolError("Table attributes must be an object")
        else:
            raise ProtocolError("Invalid Python input table")
        if type(rows) is not list or not all(type(row) is dict for row in rows):
            raise ProtocolError("Input tables must contain JSON records")


def method_refusal(value):
    """Accept only a short, explicitly named diagnostic supplied by a Method."""
    if type(value) is not dict or set(value) != {"code", "message"}:
        return None
    code, message = value["code"], value["message"]
    if (type(code) is not str or not re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", code)
            or type(message) is not str or not 0 < len(message.strip()) <= 300
            or not message.isprintable()):
        return None
    return {"code": code, "message": message.strip()}


def failure(code):
    return {"ok": False, "code": code}


ERRORS = {
    "INVALID_REQUEST", "INVALID_SOURCE", "INVALID_SIGNATURE", "INVALID_OUTPUT", "ANALYSIS_FAILED",
    "UNAVAILABLE", "BUSY", "TIMEOUT", "RESOURCE_LIMIT", "WORKER_FAILED",
}


def validate_response(value, mode):
    if type(value) is not dict or type(value.get("ok")) is not bool:
        raise ProtocolError("Invalid isolation response")
    if value["ok"] is False:
        if set(value) != {"ok", "code"} or not isinstance(value["code"], str) or value["code"] not in ERRORS:
            raise ProtocolError("Invalid isolation error response")
        return
    if set(value) != {"ok", "parameters" if mode == "check" else "result", "warnings"}:
        raise ProtocolError("Unexpected isolation response fields")
    warnings = value["warnings"]
    if type(warnings) is not list or len(warnings) > 10 or not all(type(x) is str and len(x) <= 500 for x in warnings):
        raise ProtocolError("Invalid isolation warning payload")
    if mode == "check":
        parameters = value["parameters"]
        if type(parameters) is not list or not all(type(p) is dict for p in parameters):
            raise ProtocolError("Invalid entry point signature")
        names = set()
        for p in parameters:
            if (set(p) not in ({"name", "required", "has_default"}, {"name", "required", "has_default", "default"})
                or not scalar_name(p["name"]) or p["name"] in names or type(p["required"]) is not bool
                or type(p["has_default"]) is not bool or p["required"] == p["has_default"]
                or ("default" in p) != p["has_default"]):
                raise ProtocolError("Invalid entry point parameter")
            names.add(p["name"])
