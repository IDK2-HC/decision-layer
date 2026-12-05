"""Public adapter for ordinary Python functions with governed data inputs.

Registration compiles a canonical manifest. Execution queries inputs, runs the
credential-free calculation worker and attaches evidence to the same MethodOutput.
"""

from __future__ import annotations

import inspect
import json
from hashlib import sha256

from .base import Method, MethodOutput
from .data_input import DataInput
from .function.registration import compile_function
from .function.inputs import query_inputs

# Retain these import paths for existing worker callers.
from .function.execution import _check_options, _execute_python


def _fingerprint(fn):
    try:
        return sha256(inspect.getsource(fn).encode()).hexdigest()
    except (OSError, TypeError):
        return "unavailable"


class PythonMethod(Method):
    def __init__(
        self,
        fn,
        *,
        name,
        version,
        inputs,
        parameters,
        checks,
        output,
        adapt,
        requires_packages,
        option_checks=(),
        provides=(),
        label=None,
        selection_outputs=(),
        labels=None,
        outputs=None,
    ):
        self.manifest, self.adapters = compile_function(
            fn,
            name=name,
            version=version,
            inputs=inputs,
            parameters=parameters,
            checks=checks,
            output=output,
            adapt=adapt,
            requires_packages=requires_packages,
            option_checks=option_checks,
            provides=provides,
            label=label,
            labels=labels,
        )
        self.fn = fn
        if len(set(selection_outputs)) != len(selection_outputs) or any(
            not isinstance(key, str) or not key.isidentifier()
            for key in selection_outputs
        ):
            raise ValueError("Selection outputs must have distinct identifier names")
        self.manifest.selection_outputs = list(selection_outputs)
        self.manifest.result_outputs = _declared_outputs(outputs, self.manifest)
        self.inputs = self.manifest.data_inputs
        self.checks = tuple(checks)
        self.option_checks = tuple(option_checks)
        self.output = output
        self.adapt = adapt

    async def run(self, ctx, bindings, params):
        validation = []

        options = {
            name: adapter.validate_python(params[name])
            for name, adapter in self.adapters.items()
            if name in params
        }
        if self.option_checks:
            validation = await ctx.compute(_check_options, self.option_checks, options)
            if any(check.status == "fail" for check in validation):
                return MethodOutput(validation=validation)

        rows, resolved = await query_inputs(
            ctx, self.inputs, self.manifest.roles, bindings, params
        )
        result = await ctx.compute(
            _execute_python,
            self.fn,
            rows,
            self.inputs,
            options,
            self.checks,
            self.output,
            self.adapt,
            resolved,
        )
        result.validation = [*validation, *result.validation]
        _check_declared(self.manifest, result)
        # Columns the function marked with Table(keys=…) get the semantic field the step bound (ADR-166).
        keys = getattr(result, "column_keys", None) or {}
        if keys and result.primary is not None:
            from ..core.models import ArtifactColumn

            known = {column.name for column in result.primary.columns}
            for column, role in keys.items():
                ref = bindings.get(role)
                ref = ref[0] if isinstance(ref, list) and len(ref) == 1 else ref
                spec = self.manifest.roles.get(role)
                if not isinstance(ref, str) or spec is None:
                    result.warnings.append(
                        f"Table key {column} names {role}, which is not a single bound field of this Method."
                    )
                elif column not in known:
                    result.primary.columns.append(
                        ArtifactColumn(
                            name=column,
                            ref=ref,
                            role="measure" if spec.kind == "measure" else "dimension",
                        )
                    )
        if self.manifest.source_method:
            result.runtime["python.installed_method"] = self.manifest.source_method
        result.runtime.update(
            {
                "python.function": f"{self.fn.__module__}.{self.fn.__qualname__}",
                "python.function_sha256": _fingerprint(self.fn),
                "python.inputs": json.dumps(
                    {k: v.model_dump() for k, v in self.inputs.items()}
                ),
            }
        )
        result.runtime["python.resolved_inputs"] = json.dumps(resolved)
        for index, check in enumerate(self.option_checks):
            result.runtime[f"python.option_check.{index}.sha256"] = _fingerprint(check)
        for index, check in enumerate(self.checks):
            result.runtime[f"python.check.{index}.sha256"] = _fingerprint(check)
        if self.adapt:
            result.runtime["python.output_adapter.sha256"] = _fingerprint(self.adapt)
        return result


def _declared_outputs(outputs, manifest):
    from ..core.models import ResultOutput
    from .output import Output

    if not outputs:
        return {}
    if len(outputs) != 1:
        raise ValueError("A Python Method declares one output: the table it returns")
    declared = {}
    for name, output in outputs.items():
        if not isinstance(output, Output) or not str(name).isidentifier():
            raise ValueError(
                "outputs maps an identifier to Output(keys=[...], label=...)"
            )
        keys = {}
        for key in output.keys:
            role = manifest.roles.get(key)
            if role is None or role.kind == "measure" or role.multiple:
                raise ValueError(
                    f"Output key {key} must be one of the Method's single dimension fields"
                )
            keys[key] = output.labels.get(key) or role.label or key
        declared[name] = ResultOutput(label=output.label, keys=keys, order=output.order)
    return declared


def _check_declared(manifest, result):
    """A step that declared what it hands on must return it: no key column, no result (ADR-168)."""
    from .context import Refused

    if not manifest.result_outputs or result.primary is None:
        return
    marked = set((getattr(result, "column_keys", None) or {}).values())
    for name, output in manifest.result_outputs.items():
        missing = [key for key in output.keys if key not in marked]
        if missing:
            raise Refused(
                f"The result lacks the declared {output.label} key column(s): {', '.join(missing)}"
            )


def python_method(
    fn,
    *,
    name: str,
    version: str,
    inputs: dict[str, DataInput],
    parameters=None,
    checks=(),
    output="auto",
    adapt=None,
    requires_packages=None,
    option_checks=(),
    provides=(),
    label=None,
    selection_outputs=(),
    labels=None,
    outputs=None,
) -> Method:
    """Register ordinary Python separately from data access. Scalar defaults infer option types.

    Inputs may be several governed tables. Function arguments contain data/options,
    never provider credentials. Checks receive named data inputs; failed checks stop
    calculation. A check is recorded as passed only after it actually executes.
    Column declarations matching function arguments inject resolved column names.
    Legacy DataInput.column_args remains supported. Clients select semantic refs,
    never raw columns. role="entity_key" declares the key in ordinary bindings.
    Output defaults to auto: numbers and dicts with a numeric "value" become
    estimates; DataFrames, row lists and other dicts become tables. Use output
    to override automatic adaptation. labels={"history_weeks": "Weeks of history",
    "current": "Current period"} names options, tables and period/condition inputs.
    outputs={"changes": Output(keys=["product"], label="...")} declares what later steps can
    be narrowed by (ADR-168).
    """
    return PythonMethod(
        fn,
        name=name,
        version=version,
        inputs=inputs,
        parameters=parameters,
        checks=checks,
        output=output,
        adapt=adapt,
        requires_packages=requires_packages,
        option_checks=option_checks,
        provides=provides,
        label=label or "",
        selection_outputs=selection_outputs,
        labels=labels,
        outputs=outputs,
    )
