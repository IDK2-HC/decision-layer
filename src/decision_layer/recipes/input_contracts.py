"""Validate contracted table handoffs using the compiled link and stored evidence."""
from ..i18n import _
from ..methods import InvalidBinding
from ..methods.input_contracts import check_field, check_grain, check_result_table
from .handoffs import _hint, earlier_steps
from .wiring import fixed_parameters


def result_contracts(manifest):
    pair = manifest.pair_input
    return ((name, spec) for name, spec in manifest.parameters.items()
            if spec.input_contract or spec.recorded_result or (pair and name == pair.parameter))


def checked_port(producer, spec, *, field):
    port = producer.result_ports.get(spec.result_port)
    output = producer.result_outputs.get(spec.result_port)
    if not port or port.type != "table" or (not output and not spec.recorded_result) or not (
        port.path == "primary.data" or port.path.startswith("artifacts.") and port.path.count(".") == 2
    ):
        raise InvalidBinding(_("The earlier Method has no compatible declared table port."), field=field)
    return port, output


def paired_columns(producer, port, output, keys, *, field):
    if output is None:
        raise InvalidBinding(_("The earlier Method does not declare the pair key columns."), field=field)
    # A Python result layout publishes actual row keys. ResultOutput.keys can
    # describe those roles to a reader using different, display-only labels.
    layout = getattr(getattr(producer, "registration", None), "layout", None)
    aliases = (layout.keys if layout and port.path == "primary.data"
               else {alias: role for role, alias in output.keys.items()})
    resolved = {key: aliases[key] for key in keys if key in aliases and aliases[key] in output.keys}
    if len(set(resolved.values())) != len(keys):
        raise InvalidBinding(_("The recorded table does not identify a verified pair key."), field=field)
    return resolved


def check_result_sources(recipe, registry, catalog, handoffs):
    explicit = []
    for index, step in enumerate(recipe.steps):
        target_id = step.id or f"step_{index + 1}"
        manifest = registry.get(step.method, step.method_version).manifest
        priors = dict(earlier_steps(recipe, index))
        for name, spec in result_contracts(manifest):
            field = f"params.{name}"
            contract = spec.input_contract
            if name in fixed_parameters(recipe, step):
                raise InvalidBinding(_("A contracted table needs an earlier result, not a fixed value."), field=field)
            expr = step.params.get(name)
            if expr is None:
                links = [link for link in handoffs if link["to_step_id"] == target_id
                         and link["target_input"] == name and link["kind"] == "port"]
                if not links:
                    continue  # The compiler reports the missing required input.
                if len(links) != 1:
                    raise InvalidBinding(_("Use a table port from an earlier step."), field=field)
                source_id = links[0]["from_step_id"]
            else:
                if not isinstance(expr, str) or not expr.startswith("$steps."):
                    raise InvalidBinding(_("Use the declared earlier table port."), field=field)
                source_id = expr.split(".", 2)[1]
            source = priors.get(source_id)
            if source is None:
                raise InvalidBinding(_("Use a table port from an earlier step."), field=field)
            method = registry.get(source.method, source.method_version)
            producer = method.manifest
            port, output = checked_port(producer, spec, field=field)
            if expr is not None and expr != f"$steps.{source_id}.{port.path}":
                raise InvalidBinding(_("Use the declared earlier table port."), field=field)
            if expr is not None:
                explicit.append(_hint(source_id, target_id, port.label, name, None, "port"))
            pair = manifest.pair_input
            if pair and name == pair.parameter:
                paired_columns(method, port, output, pair.keys, field=field)
            if contract is None:
                continue
            roles = {alias: role for role, alias in output.keys.items()}
            if len(roles) != len(output.keys) or set(roles) != set(contract.columns):
                raise InvalidBinding(_("The recorded result does not identify all contracted columns."), field=field)
            keys = []
            key_kinds = set()
            for column, expected in contract.columns.items():
                role_name = roles[column]
                ref = source.bindings.get(role_name)
                role = producer.roles.get(role_name)
                obj = catalog.get(ref) if isinstance(ref, str) else None
                check_field(expected, obj, field=field)
                if role is None:
                    raise InvalidBinding(_("The earlier table column has no declared role."), field=field)
                if obj.kind in ("dimension", "time_dimension"):
                    keys.append(column)
                    key_kinds.add("entity" if role.kind == "entity" else obj.kind)
            granularities = {spec.time_granularity for spec in producer.data_inputs.values()
                             if spec.time_granularity and all(
                                 key in spec.columns or key in spec.measures or key in spec.dimensions or key == spec.entity
                                 for key in roles.values()
                             )}
            granularity = next(iter(granularities)) if len(granularities) == 1 and "time_dimension" in key_kinds else None
            check_grain(contract, "entity" if "entity" in key_kinds else "aggregate", keys,
                        field=field, time_granularity=granularity)
    return explicit


def check_recorded_result_inputs(run, step, method, registry, catalog, resolutions):
    refs = {}
    for name, spec in result_contracts(method.manifest):
        field = f"params.{name}"
        evidence = next((item["source"] for item in resolutions if item["field"] == field), {})
        source = next((entry for entry in reversed(run.steps) if entry.step.id == evidence.get("step_id")), None)
        invocation = run.recipe_invocation
        plan = run.recipe_snapshot.compiled_plan if run.recipe_snapshot else None
        aliases = invocation.step_id_map if invocation else {}
        links = [link for link in (plan.handoffs or []) if link.kind == "port" and link.target_input == name
                 and aliases.get(link.to_step_id, link.to_step_id) == step.id] if plan else []
        if (step.exploration or evidence.get("source") != "step" or source is None
                or not invocation or source.invocation_id != invocation.id or source.result.status != "success"
                or len(links) != 1 or aliases.get(links[0].from_step_id, links[0].from_step_id) != source.step.id):
            raise InvalidBinding(_("A contracted table requires a successful producer in this invocation."), field=field)
        producer = registry.get(source.step.method, source.step.method_version)
        port, output = checked_port(producer.manifest, spec, field=field)
        if evidence.get("output") != port.path:
            raise InvalidBinding(_("The recorded table was read from the wrong result port."), field=field)
        artifact = source.result.primary
        if port.path != "primary.data":
            index = int(port.path.split(".")[1])
            artifact = source.result.artifacts[index] if index < len(source.result.artifacts) else None
        if not artifact or artifact.type != "table" or not isinstance(artifact.data, list) or artifact.data != step.params.get(name):
            raise InvalidBinding(_("The input does not match the table recorded by the producer."), field=field)
        pair = method.manifest.pair_input
        if pair and name == pair.parameter:
            roles = paired_columns(producer, port, output, pair.keys, field=field)
            verified = []
            for key, role in roles.items():
                columns = [column for column in artifact.columns if column.name == key]
                ref = source.step.bindings.get(role)
                obj = catalog.get(ref) if isinstance(ref, str) else None
                if (len(columns) != 1 or not obj or not obj.public or obj.kind != "dimension"
                        or columns[0].role != "dimension" or columns[0].ref != ref):
                    raise InvalidBinding(_("The recorded table does not identify a verified pair key."), field=field)
                verified.append(ref)
            refs[name] = verified
        elif spec.recorded_result:
            refs[name] = list(dict.fromkeys(
                ref for ref in source.result.provenance.semantic_refs
                if (obj := catalog.get(ref)) and obj.public
            ))
        if spec.input_contract:
            expected = {column: source.step.bindings.get(role) for role, column in output.keys.items()}
            if any(expected.get(column.name) != column.ref for column in artifact.columns):
                raise InvalidBinding(_("The recorded table was read from the wrong result port."), field=field)
            check_result_table(spec.input_contract, artifact, artifact.data, catalog, field=field)
            refs[name] = [column.ref for column in artifact.columns]
    return refs
