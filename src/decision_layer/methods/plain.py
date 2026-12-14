"""Run a published, ordinary Python function through the governed query path."""

import ast
from datetime import date, timedelta
from hashlib import sha256
import json
from keyword import iskeyword
import time
from typing import Literal

from packaging.specifiers import SpecifierSet
from pydantic import BaseModel, ConfigDict, Field
from pydantic_core import to_jsonable_python

from ..core.models import (
    Artifact, ArtifactColumn, BoundPairInput, DataInput, DatasetSpec, Filter, MethodManifest, MethodSource,
    ParamSpec, RoleSpec, SelectionCandidate, SelectionCondition, SelectionOutput,
    SourceFile, TimeScope, ValidationResult,
)
from ..core.periods import checked_range
from ..i18n import _
from .base import Method, MethodOutput
from .context import Refused
from .data import MethodData
from .function.execution import adapt_result, prepare_inputs
from .function.inputs import query_inputs
from .isolation import ensure_isolation_ready, execute_isolated
from .skills import python_skill_guide, python_skill_header
from ..isolated_protocol import method_refusal


class PairInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parameter: str
    table: str
    keys: tuple[str, str]
    date_role: str
    indexed_date: str
    line_role: str
    measure_role: str
    cube: str
    members: dict[str, str]
    row_limit: int = Field(default=2000, ge=1, le=5000)


class ResultLayout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    keys: dict[str, str] = Field(default_factory=dict)
    detail_title: str | None = None
    ranked_output: str | None = None
    ranking_role: str | None = None
    ranking_input: str | None = None
    ranking_comparison_input: str | None = None


class PlainRegistration(BaseModel):
    """Generated release metadata. It is separate from both authoring files."""

    model_config = ConfigDict(extra="forbid")
    manifest: MethodManifest
    source_sha256: str
    catalog_dates: bool = False
    pairs: PairInput | BoundPairInput | None = None
    layout: ResultLayout | None = None
    options: list[str] = Field(default_factory=list)
    input_origin: Literal["plain_defaults", "author_input_mapping", "compiled_registration"] = "compiled_registration"


def digest(text: str) -> str:
    return sha256(text.encode()).hexdigest()


def _plain_arguments(parameters):
    tables = {p["name"] for p in parameters if p["required"]}
    options = {}
    kinds = {bool: "boolean", int: "integer", float: "number", str: "string"}
    for param in parameters:
        if param["name"] not in tables:
            default = param.get("default")
            if type(default) not in kinds:
                raise ValueError("Give optional arguments a string, number, or boolean default.")
            options[param["name"]] = ParamSpec(type=kinds[type(default)], default=default)
    return tables, options


def _input_roles(inputs, options, *, prior=None):
    roles, parameters = {}, dict(options)
    for name, spec in inputs.items():
        if not name.isidentifier() or iskeyword(name):
            raise ValueError(f"Input table {name!r} must match a Python argument.")
        previous = prior.data_inputs.get(name) if prior else None
        if (spec.format != "dataframe" or spec.column_args
                or ((spec.measures or spec.dimensions or (spec.entity and spec.entity not in spec.columns))
                    and spec != previous)):
            raise ValueError(f"Input {name!r} must declare named columns including its entity key, if any.")
        current = dict(spec.columns)
        if spec.date_role:
            current[spec.date_role] = RoleSpec(kind="time_dimension", data_type="time", label="Date basis")
        if previous is not None:
            current.update({role: prior.roles[role] for role in (*spec.measures, *spec.dimensions, spec.entity)
                            if role and role not in current})
        for role, definition in current.items():
            if role in roles and roles[role] != definition:
                raise ValueError(f"Use the same definition for column {role!r} across input tables.")
            roles[role] = definition
        for param, kind in ((spec.period_parameter, "date_range"), (spec.filters_parameter, "filters")):
            if not param:
                continue
            previous_parameter = prior.parameters.get(param) if prior else None
            if not param.isidentifier() or iskeyword(param) or param in options or param in inputs:
                raise ValueError(f"Query input {param!r} must have its own name, separate from Python arguments.")
            if param in parameters and parameters[param].type != kind:
                raise ValueError(f"Query input {param!r} has conflicting types.")
            if previous_parameter and previous_parameter.type != kind:
                raise ValueError(f"Query input {param!r} has a different type in the published Method.")
            parameters[param] = previous_parameter or ParamSpec(
                type=kind, required=kind == "date_range", default=None if kind == "date_range" else [],
                meaning="period" if kind == "date_range" else "option",
            )
    return roles, parameters


def create_registration(source, *, name, version, label, description, parameters, data_inputs=None, header=None):
    """Keep the single-table shortcut and register explicit tables by ordinary argument name."""
    tables, options = _plain_arguments(parameters)
    results = header.result_inputs if header else {}
    if set(results) - tables:
        raise ValueError("Result inputs must be required analyze arguments.")
    tables -= results.keys()
    options.update(results)
    if results and not tables and data_inputs is None:
        data_inputs = {}
    if data_inputs is None:
        if len(tables) != 1:
            raise ValueError("Define an input table for each required analyze argument in Inputs and results.")
        roles = {
            "group": RoleSpec(kind="dimension", label="Group", required=False),
            "value": RoleSpec(kind="measure", label="Value", default_binding="primary_metric"),
        }
        data_inputs = {next(iter(tables)): DataInput(columns=roles, require_complete=True)}
        origin = "plain_defaults"
        query_parameters = options
    else:
        if set(data_inputs) != tables:
            raise ValueError("Input table names must match the required arguments of analyze exactly.")
        roles, query_parameters = _input_roles(data_inputs, options)
        origin = "author_input_mapping"

    pair = header.pair_input if header else None
    if pair:
        if pair.date_lookup_role in roles:
            raise ValueError("The pair date lookup role must be separate from returned columns and the date basis.")
        roles[pair.date_lookup_role] = RoleSpec(kind="dimension", data_type="string", label="Date lookup")
    capabilities = list(dict.fromkeys(
        "entity_grain_queries" if spec.entity else "aggregate_queries" for spec in data_inputs.values()
    ))
    packages = header.requires_packages if header else {}
    for package, constraint in packages.items():
        if not package or not package[0].isalnum() or not all(c.isascii() and (c.isalnum() or c in "._-") for c in package):
            raise ValueError("Dependencies require package names and version constraints.")
        SpecifierSet(constraint)
    manifest = MethodManifest(
        name=name, version=version, label=label, description=description,
        kind=header.kind if header else "query",
        execution="dataframe", roles=roles, parameters=query_parameters,
        outputs=header.outputs if header else ["table", "estimate"],
        provides=header.provides if header else [],
        requires_packages=packages,
        requires_period=True, requires_capabilities=capabilities, data_inputs=data_inputs, pair_input=pair,
    )
    return PlainRegistration(manifest=manifest, source_sha256=digest(source), options=list(options), pairs=pair,
                             catalog_dates=len(tables) > 1, input_origin=origin)


def revise_registration(base, source, version, signature, data_inputs=None, *, header=None):
    current = base.manifest
    if header is not None:
        current = current.model_copy(update={"label": header.label or current.label, "description": header.description})
    if header is not None and header.pair_input is not None:
        updated = create_registration(source, name=current.name, version=version, label=current.label,
                                      description=current.description, parameters=signature,
                                      data_inputs=data_inputs if data_inputs is not None else current.data_inputs, header=header)
        if base.layout and set(base.layout.keys.values()) - updated.manifest.roles.keys():
            raise ValueError("Keep the roles used by the published result columns.")
        return updated.model_copy(update={"layout": base.layout})
    if base.input_origin != "compiled_registration" and not base.layout and not base.pairs:
        declared = data_inputs
        if declared is None and base.input_origin == "author_input_mapping":
            declared = current.data_inputs
        return create_registration(source, name=current.name, version=version, label=current.label,
                                   description=current.description, parameters=signature, data_inputs=declared, header=header)
    if data_inputs is None or data_inputs == current.data_inputs:
        check_signature(base, signature)
        return base.model_copy(update={"manifest": current.model_copy(update={"version": version}),
                                       "source_sha256": digest(source)})
    if base.layout:
        check_signature(base, signature)
        if set(data_inputs) != set(current.data_inputs):
            raise ValueError("Keep the input table names used by the published result contract.")
        if base.pairs and data_inputs[base.pairs.table] != current.data_inputs[base.pairs.table]:
            raise ValueError("Keep the input table used by the published product and customer pair query.")
        roles, query_parameters = _input_roles(data_inputs, {}, prior=current)
        result_roles = set(base.layout.keys.values())
        if base.layout.ranking_role:
            result_roles.add(base.layout.ranking_role)
        if any(roles.get(role) != current.roles.get(role) for role in result_roles):
            raise ValueError("Keep the input definitions used as keys in the published result.")
        updated = current.model_copy(update={"version": version, "data_inputs": data_inputs, "roles": roles,
                                              "parameters": {**current.parameters, **query_parameters}})
        return base.model_copy(update={"manifest": updated, "source_sha256": digest(source),
                                       "input_origin": "author_input_mapping"})
    return create_registration(source, name=current.name, version=version, label=current.label,
                               description=current.description, parameters=signature, data_inputs=data_inputs, header=header)


def check_signature(registration, signature):
    expected = set(registration.manifest.data_inputs) | set(registration.options)
    actual = {entry["name"] for entry in signature}
    if actual != expected:
        raise ValueError("The analyze arguments differ from the checked table and option names.")


class LegacyRegistration(ValueError):
    pass


def source_signature(source: str) -> list[dict]:
    """Read a project Method's signature without importing its code on the host."""
    tree = ast.parse(source)
    compile(tree, "method.py", "exec")
    if any(
        (isinstance(node, ast.ImportFrom)
         and node.module in {"decision_layer.methods", "decision_layer.methods.python", "decision_layer.methods.data_input"}
         and any(alias.name in {"python_method", "DataInput", "Column"} for alias in node.names))
        or (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id in {"METHOD", "METHODS"})
        for node in ast.walk(tree)
    ):
        raise LegacyRegistration("Migrate this Python Method to SKILL.md and an ordinary analyze function.")
    definitions = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and node.name == "analyze"]
    if len(definitions) != 1 or not isinstance(definitions[0], ast.FunctionDef) or definitions[0].decorator_list:
        raise ValueError("Define one ordinary synchronous analyze function in method.py.")
    args = definitions[0].args
    if args.posonlyargs or args.vararg or args.kwarg:
        raise ValueError("Use named table and option arguments in analyze.")
    defaults = [None] * (len(args.args) - len(args.defaults)) + args.defaults
    signature = []
    for argument, default in zip(args.args + args.kwonlyargs, defaults + args.kw_defaults):
        entry = {"name": argument.arg, "required": default is None}
        if default is not None:
            try:
                entry["default"] = ast.literal_eval(default)
            except (ValueError, SyntaxError) as exc:
                raise ValueError("Give optional arguments a string, number, or boolean default.") from exc
        signature.append(entry)
    return signature


def register_source(source, guide, *, signature=None, base=None, data_inputs=None):
    """Compile the same source pair for a project or a reviewed MCP publication."""
    header, _body = python_skill_header(guide)
    declared = header.data_inputs
    if declared is not None and data_inputs is not None and declared != data_inputs:
        raise ValueError("Declare matching inputs in SKILL.md or the compatible data_inputs field.")
    static_signature = source_signature(source)
    if signature is None:
        signature = static_signature
    elif any(
        registered.get(key) != parsed.get(key)
        for registered, parsed in zip(signature, static_signature, strict=True)
        for key in ("name", "required", "default")
    ):
        raise ValueError("The isolated signature must match the analyze function declared in method.py.")
    inputs = declared if declared is not None else data_inputs
    if base is not None:
        if base.manifest.name != header.name:
            raise ValueError("Bundled SKILL.md name must match the active Method.")
        return revise_registration(base, source, header.version, signature, inputs, header=header)
    return create_registration(
        source, name=header.name, version=header.version, label=header.label or header.name,
        description=header.description, parameters=signature, data_inputs=inputs, header=header,
    )


class PlainPythonMethod(Method):
    plain_authoring = True

    def __init__(self, source: str, guide: str, registration: PlainRegistration, *, origin="installed"):
        if digest(source) != registration.source_sha256:
            raise ValueError("Published Python source does not match its checked revision.")
        if registration.manifest.implementation != "python":
            raise ValueError("A Python source bundle needs a Python registration.")
        bound_pair = registration.pairs if isinstance(registration.pairs, BoundPairInput) else None
        if registration.manifest.pair_input != bound_pair:
            raise ValueError("Compiled pair inputs must agree with the published Method manifest.")
        self.manifest = registration.manifest.model_copy(deep=True)
        self.registration = registration
        self.input_origin = registration.input_origin
        self.source = source
        self.skill_markdown = guide
        self.guide = python_skill_guide(
            guide, self.manifest.name, self.manifest.version, manifest=self.manifest
        )
        self.source_snapshot = MethodSource(
            name=self.manifest.name, version=self.manifest.version, origin=origin,
            authoring_content=source, editor_content=source,
            files=[SourceFile(name="method.py", content=source, sha256=registration.source_sha256),
                   SourceFile(name="SKILL.md", content=guide, sha256=self.guide.sha256)],
        )

    async def run(self, ctx, bindings, params):
        await ensure_isolation_ready()
        inputs = self.manifest.data_inputs
        if isinstance(self.registration.pairs, BoundPairInput):
            from .function.pairs import query_bound_pairs
            rows, resolved, pairs = await query_bound_pairs(ctx, self.manifest, bindings, params)
        elif self.registration.pairs:
            rows, resolved, pairs = await _query_pairs(ctx, self.registration.pairs, inputs, bindings, params)
        else:
            rows, resolved = await query_inputs(
                ctx, inputs, self.manifest.roles, bindings, params, catalog_dates=self.registration.catalog_dates,
            )
            pairs = {}
        _unused_tables, _unused_column_args, validation = prepare_inputs(
            rows, inputs, resolved, materialize=False,
        )
        if any(check.status == "fail" for check in validation):
            return MethodOutput(validation=validation)
        tables = {
            name: {"rows": data, "columns": resolved[name]["columns"],
                   "attrs": {key: resolved[name][key] for key in ("semantic_refs", "filters")}}
            for name, data in rows.items()
        }
        options = {key: params[key] for key in self.registration.options if key in params}
        options.update(pairs)
        deadline = ctx.execution_policy.deadline_seconds if ctx.execution_policy else 120
        remaining = deadline - (time.monotonic() - ctx._started)
        if remaining <= 0:
            raise Refused(_("The execution deadline expired before the isolated computation started."))
        packet = await execute_isolated(self.source, to_jsonable_python(tables), to_jsonable_python(options),
                                        timeout=remaining)
        value = packet["result"]
        layout = self.registration.layout
        if isinstance(value, dict) and set(value) == {"refusal"}:
            refusal = method_refusal(value["refusal"])
            if refusal is None:
                raise Refused("The Python analysis returned an invalid refusal.")
            result = MethodOutput(validation=[ValidationResult(
                validator="python.analyze", status="fail", **refusal
            )])
        else:
            output = self.manifest.outputs
            mode = output[0] if len(output) == 1 and output[0] == "estimate" else "auto"
            result = (_result(value, layout, bindings, resolved, rows) if layout
                      else adapt_result(value, mode))
        result.warnings.extend(packet.get("warnings") or [])
        if isinstance(self.registration.pairs, BoundPairInput):
            omitted = resolved[self.registration.pairs.table]["omitted_pairs"]
            if omitted:
                result.warnings.append(_("Excluded {count} rows without a verified second key.", count=omitted))
        elif isinstance(self.registration.pairs, PairInput):
            parameter = self.registration.pairs.parameter
            key = self.registration.pairs.keys[1]
            omitted = sum(row.get(key) is None for row in params[parameter])
            if omitted:
                result.warnings.append(_(
                    "Excluded {count} products with no verified contributing customer from the pricing comparison.",
                    count=omitted,
                ))
        result.validation = [*validation, *result.validation]
        result.runtime.update({
            "python.function": "method.py:analyze",
            "python.function_sha256": self.registration.source_sha256,
            "python.resolved_inputs": json.dumps(resolved, ensure_ascii=False),
            "python.execution": "isolated-json",
        })
        return result


def _result(value, layout, bindings, resolved, rows):
    from .output import Table

    if not isinstance(value, dict) or not isinstance(value.get("rows"), list):
        raise Refused("The calculation did not return its published result table.")
    primary = value["rows"]
    columns = []
    for output, role in layout.keys.items():
        if any(output not in row for row in primary) or role not in bindings:
            raise Refused("The result did not preserve the published handoff columns.")
        columns.append(ArtifactColumn(name=output, ref=bindings[role], role="dimension"))
    result = Table(primary, title=layout.title, columns=columns, warnings=value.get("warnings") or [])
    if layout.detail_title:
        result.artifacts.append(Artifact(type="table", title=layout.detail_title, data=value["detail"]))
    if layout.ranked_output:
        role = layout.ranking_role
        ref = bindings[role]
        source = layout.ranking_input
        inherited = [Filter.model_validate(raw) for raw in resolved[source]["filters"]]
        participating = [source]
        if comparison := layout.ranking_comparison_input:
            before = resolved[comparison]
            previous_filters = [Filter.model_validate(raw) for raw in before["filters"]]
            if before["semantic_refs"].get(role) != ref or previous_filters != inherited:
                raise Refused("The ranked comparison must use the same group field and filters in both periods.")
            participating.append(comparison)
        observed = {row[role] for name in participating for row in rows[name]}
        ranking = value["ranking"]
        seen, candidates = set(), []
        for item in ranking:
            group = item["group"]
            if group not in observed or group in seen:
                raise Refused("The ranked result contains a duplicate or unobserved group.")
            seen.add(group)
            candidates.append(SelectionCandidate(
                path=[SelectionCondition(member=ref, value=group)],
                filters=[*inherited, Filter(member=ref, operator="equals", values=[group])],
                score=item["change"],
            ))
        result.selections[layout.ranked_output] = SelectionOutput(
            complete=True, rank_by="primary_change", direction="desc", candidates=candidates,
        )
    return result


async def _query_pairs(ctx, pair, inputs, bindings, params):
    spec = inputs[pair.table]
    dates = checked_range(params[spec.period_parameter])
    start, end = map(date.fromisoformat, dates)
    if start.weekday() != 0 or (end - start).days != 6 or (ctx.scope.date_range and
            (dates[0] < ctx.scope.date_range[0] or dates[1] > ctx.scope.date_range[1])):
        raise Refused(_("Pricing requires a Monday through Sunday period within the Run scope."))
    first, second = pair.keys
    targets = {}
    for row in params[pair.parameter]:
        a, b = row.get(first), row.get(second)
        if not isinstance(a, str) or not a or (b is not None and (not isinstance(b, str) or not b)):
            raise Refused(_("The product and customer pairs to verify could not be determined."))
        if b is not None:
            targets[(a, b)] = None
    if not 1 <= len(targets) <= 20:
        raise Refused(_("Pricing requires 1 to 20 product and customer pairs."))
    selected = {role: bindings[role] for role in (*spec.columns, pair.date_role)}
    cube = selected[pair.date_role].rsplit("/", 1)[0]
    actual = {role: ref.rsplit("/", 1)[-1] for role, ref in selected.items()}
    if (cube.rsplit("/", 1)[-1] != pair.cube or actual != pair.members
            or any(ref.rsplit("/", 1)[0] != cube for ref in selected.values())):
        raise Refused(_("Bind the pricing roles to the same approved-price Cube."))
    raw_date = f"{cube}/{pair.indexed_date}"
    days = [(start + timedelta(days=offset)).strftime("%Y%m%d") for offset in range(7)]
    if any(item.member.rsplit("/", 1)[0] != cube for item in ctx.scope.filters):
        raise Refused(_("The shared Run conditions cannot be applied to the pricing Cube as written."))
    output = []
    for a, b in targets:
        budget = pair.row_limit - len(output)
        query = DatasetSpec(
            grain="aggregate", measures=[selected[pair.measure_role]],
            dimensions=[ref for name, ref in selected.items() if name != pair.measure_role],
            time=TimeScope(dimension=selected[pair.date_role], date_range=dates),
            filters=[*ctx.scope.filters, Filter(member=raw_date, operator="equals", values=days),
                     Filter(member=selected[first], operator="equals", values=[a]),
                     Filter(member=selected[second], operator="equals", values=[b])],
            limit_rows=budget + 1,
        )
        dataset = await ctx.dataset(query, with_sql=ctx.provider.capabilities().compiled_sql,
                                    label="pricing:exact_product_customer")
        if len(dataset.rows) > budget or not dataset.provenance or any(
            item.retrieval_complete is not True for item in dataset.provenance
        ):
            raise Refused(_("The query did not retrieve every shipment row for the product and customer pair."))
        fetched = MethodData(dataset, {name: [(name, ref)] for name, ref in selected.items()}).records()
        if any((row[first], row[second]) != (a, b) for row in fetched):
            raise Refused(_("The pricing query returned a product and customer pair that was not requested."))
        output.extend(fetched)
    return {pair.table: output}, {pair.table: {
        "columns": list(selected), "semantic_refs": selected, "measures": [pair.measure_role],
        "grain_keys": [pair.line_role], "retrieval_complete": True, "filters": [],
    }}, {pair.parameter: [{first: a, second: b} for a, b in targets]}
