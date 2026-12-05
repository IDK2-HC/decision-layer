"""Entry point inside the isolated container. Run one plain analysis per process."""

import contextlib
import inspect
import math
import os
import sys
import warnings
from collections.abc import Mapping
from datetime import date, datetime
from types import ModuleType

from decision_layer.isolated_protocol import (
    MAX_DEPTH,
    MAX_INPUT_BYTES,
    MAX_OUTPUT_BYTES,
    ProtocolError,
    encode,
    failure,
    json_tree,
    method_refusal,
    read_worker_input,
    validate_request,
)


def load_entry(source):
    module = ModuleType("dl_user_method")
    module.__file__ = "method.py"
    sys.modules[module.__name__] = module
    exec(compile(source, module.__file__, "exec"), vars(module))
    return getattr(module, "analyze", None)


def read_signature(function):
    if not inspect.isfunction(function) or function.__name__ != "analyze" or inspect.iscoroutinefunction(function):
        raise ProtocolError("Invalid Python entry point")
    signature = inspect.signature(function, follow_wrapped=False, eval_str=False)
    params = []
    for arg in signature.parameters.values():
        if arg.kind not in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY):
            raise ProtocolError("Unnamed Python arguments are unsupported")
        has_default = arg.default is not inspect.Parameter.empty
        item = {"name": arg.name, "required": not has_default, "has_default": has_default}
        if has_default:
            item["default"] = normalize_result(arg.default)
        params.append(item)
    return signature, params


def materialize(tables):
    if not tables:
        return {}
    import pandas as pd

    result = {}
    for name, table in tables.items():
        if isinstance(table, list):
            result[name] = pd.DataFrame(table)
            continue
        frame = pd.DataFrame(table["rows"], columns=table.get("columns"))
        frame.attrs.update(table.get("attrs", {}))
        result[name] = frame
    return result


def normalize_result(value, depth=0):
    if depth > MAX_DEPTH:
        raise ProtocolError("The result cannot be represented as JSON")
    if value is None or type(value) in (bool, int, str):
        return value
    if type(value) is float:
        if math.isnan(value):
            return None
        if math.isfinite(value):
            return value
        raise ProtocolError("The result contains an infinite number")
    import numpy as np
    import pandas as pd

    if isinstance(value, pd.DataFrame):
        if not value.columns.is_unique:
            raise ProtocolError("The result contains duplicate column names")
        value = value.to_dict(orient="records")
    if value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, np.generic):
        return normalize_result(value.item(), depth + 1)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Mapping) and all(type(key) is str for key in value):
        return {key: normalize_result(item, depth + 1) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize_result(item, depth + 1) for item in value]
    raise ProtocolError("The result cannot be represented as JSON")


def one_job(request):
    validate_request(request)
    try:
        function = load_entry(request["source"])
    except Exception:
        return failure("INVALID_SOURCE")
    try:
        signature, params = read_signature(function)
        json_tree(params)
    except (TypeError, ValueError):
        return failure("INVALID_SIGNATURE")
    if request["mode"] == "check":
        return {"ok": True, "parameters": params, "warnings": []}

    try:
        arguments = signature.bind(**materialize(request["tables"]), **request["options"])
    except TypeError:
        return failure("INVALID_SIGNATURE")
    try:
        with warnings.catch_warnings(record=True) as observed:
            warnings.simplefilter("always")
            result = function(*arguments.args, **arguments.kwargs)
    except ValueError as exc:
        refusal = method_refusal(dict(zip(("code", "message"), exc.args))) if len(exc.args) == 2 else None
        if refusal is None:
            return failure("ANALYSIS_FAILED")
        result = {"refusal": refusal}
    except Exception:
        return failure("ANALYSIS_FAILED")
    try:
        result = normalize_result(result)
    except (TypeError, ValueError, RecursionError):
        return failure("INVALID_OUTPUT")
    return {"ok": True, "result": result,
            "warnings": list(dict.fromkeys(str(item.message)[:500] for item in observed))[:10]}


def main():
    # Keep normal Python and native dependency output out of the wire stream.
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb") as response, open(os.devnull, "w") as quiet:
        os.dup2(quiet.fileno(), sys.stdout.fileno())
        os.dup2(quiet.fileno(), sys.stderr.fileno())
        with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
            try:
                request = read_worker_input(sys.stdin.buffer, MAX_INPUT_BYTES)
                result = one_job(request)
            except ProtocolError:
                result = failure("INVALID_REQUEST")
            except BaseException:
                result = failure("WORKER_FAILED")
            try:
                packet = encode(result, MAX_OUTPUT_BYTES)
            except (UnicodeError, ValueError):
                packet = encode(failure("INVALID_OUTPUT"), MAX_OUTPUT_BYTES)
            response.write(packet)


if __name__ == "__main__":
    main()
