"""Fail-closed checks for opt-in v1 input contracts."""
from datetime import datetime
from math import isfinite

from .registry import InvalidBinding, MethodRegistry
from ..i18n import _


def check_field(contract, obj, *, field):
    if not obj or not obj.public:
        raise InvalidBinding(_("A contracted field is unavailable in the caller's catalog."), field=field)
    if contract.allowed_refs and obj.ref not in contract.allowed_refs:
        raise InvalidBinding(_("The field is outside the input's approved references."), field=field)
    for key in ("concept", "unit"):
        expected = getattr(contract, key)
        if expected is not None and obj.metadata.get(key) != expected:
            raise InvalidBinding(_("The catalog does not verify the input's required {attribute}.", attribute=key), field=field)


def check_grain(contract, grain, keys, *, field, time_granularity=None):
    if (contract.grain != grain or set(contract.keys) != set(keys)
            or contract.time_granularity is not None and contract.time_granularity != time_granularity):
        raise InvalidBinding(_("The input grain or its declared keys do not match."), field=field)


def bound_ref(role, bindings, catalog):
    """A resolved scalar binding must name an object visible to this caller."""
    value = bindings.get(role)
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    obj = catalog.get(value) if isinstance(value, str) else None
    if not obj or not obj.public:
        raise InvalidBinding(_("Choose one visible field for this input."), field=f"bindings.{role}")
    return obj


def bound_date(role, bindings, catalog):
    obj = bound_ref(role, bindings, catalog)
    if obj.kind != "time_dimension" or obj.data_type != "time":
        raise InvalidBinding(_("Choose a governed date field for this input."), field=f"bindings.{role}")
    return obj.ref


def check_pair_model(manifest, bindings, catalog):
    pair = manifest.pair_input
    table = manifest.data_inputs[pair.table]
    date = bound_date(table.date_role, bindings, catalog)
    names = (*table.columns, pair.date_lookup_role)
    model = date.rsplit("/", 1)[0]
    selected = {}
    for role in names:
        obj = bound_ref(role, bindings, catalog)
        MethodRegistry.check_role(role, manifest.roles[role], obj, catalog)
        if role in (*pair.keys, pair.line_role) and obj.kind != "dimension":
            raise InvalidBinding(_("Paired row keys must be dimensions."), field=f"bindings.{role}")
        if obj.ref.rsplit("/", 1)[0] != model:
            raise InvalidBinding(_("The paired row fields must belong to a single model."), field=f"bindings.{role}")
        selected[role] = obj.ref
    if len(set(selected.values()) | {date}) != len(selected) + 1:
        raise InvalidBinding(_("The paired row fields must select distinct columns."), field=f"bindings.{pair.date_lookup_role}")
    return {**selected, table.date_role: date}


def check_query_inputs(manifest, bindings, catalog):
    if manifest.pair_input:
        check_pair_model(manifest, bindings, catalog)
    for name, spec in manifest.data_inputs.items():
        if spec.date_role:
            bound_date(spec.date_role, bindings, catalog)
        contract = spec.input_contract
        if not contract:
            continue
        if spec.entity:
            keys = [spec.entity if spec.entity in spec.columns else "unit"]
        else:
            keys = []
            for role in dict.fromkeys([*spec.dimensions, *spec.columns]):
                value = bindings.get(role)
                refs = value if isinstance(value, list) else [value] if value else []
                for index, ref in enumerate(refs):
                    obj = catalog.get(ref)
                    if obj and obj.public and obj.kind in ("dimension", "time_dimension"):
                        keys.append(f"{role}_{index}" if manifest.roles[role].multiple else role)
        if spec.time_granularity:
            keys.append("time")
        if manifest.pair_input and manifest.pair_input.table == name:
            keys = [manifest.pair_input.line_role]
        check_grain(contract, "entity" if spec.entity else "aggregate", keys, field=name, time_granularity=spec.time_granularity)


def time_key(value, granularity=None):
    if not isinstance(value, str):
        return None
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    day = timestamp.date()
    if granularity:
        if any((timestamp.hour, timestamp.minute, timestamp.second, timestamp.microsecond)):
            return None
        if granularity == "week" and day.weekday() != 0:
            return None
        if granularity in ("month", "quarter", "year") and day.day != 1:
            return None
        if granularity == "quarter" and day.month not in (1, 4, 7, 10):
            return None
        if granularity == "year" and day.month != 1:
            return None
        return day
    return timestamp


def check_value(value, kind, granularity=None):
    if kind == "number":
        return type(value) is int or type(value) is float and isfinite(value)
    if kind == "boolean":
        return type(value) is bool
    if kind == "time":
        return time_key(value, granularity) is not None
    return isinstance(value, str) and bool(value.strip())


def check_result_table(contract, artifact, rows, catalog, *, field):
    by_name = {col.name: col for col in artifact.columns}
    if len(by_name) != len(artifact.columns) or set(by_name) != set(contract.columns):
        raise InvalidBinding(_("The recorded result does not identify all contracted columns."), field=field)
    keys = [column for column in artifact.columns if column.role in ("dimension", "time", "entity")]
    grain = "entity" if any(col.role == "entity" for col in keys) else "aggregate"
    granularities = {col.granularity for col in keys if col.role == "time"}
    granularity = next(iter(granularities)) if len(granularities) == 1 else None
    check_grain(contract, grain, [col.name for col in keys], field=field, time_granularity=granularity)
    kinds = {}
    for name, expected in contract.columns.items():
        col = by_name[name]
        obj = catalog.get(col.ref)
        check_field(expected, obj, field=field)
        role = {"time": "time_dimension", "entity": "dimension"}.get(col.role, col.role)
        if obj.kind != role:
            raise InvalidBinding(_("A recorded column has the wrong role for the input."), field=field)
        kinds[name] = obj.data_type
    if not isinstance(rows, list) or not rows:
        raise InvalidBinding(_("The contracted result table has no rows."), field=field)
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(kinds) or any(
            not check_value(row[name], kind, by_name[name].granularity) for name, kind in kinds.items()
        ):
            raise InvalidBinding(_("The contracted result has a missing or invalid value."), field=field)
        key = tuple(time_key(row[name], by_name[name].granularity) if kinds[name] == "time" else row[name]
                    for name in contract.keys)
        if key in seen:
            raise InvalidBinding(_("The contracted result has duplicate grain keys."), field=field)
        seen.add(key)
