"""Bounded row retrieval for pairs supplied by a verified earlier result."""

from datetime import date, timedelta

from ...core.models import DatasetSpec, Filter
from ...i18n import _
from ..context import Refused
from ..data import MethodData
from ..input_contracts import check_grain, check_pair_model, check_value, time_key
from .inputs import bound_time_scope, check_whole_period


def _row_pairs(rows, keys, kinds, *, omit_missing_second):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 20:
        raise Refused(_("Choose between one and twenty verified pairs."))
    first, second = keys
    values, omitted = [], 0
    for row in rows:
        if not isinstance(row, dict) or not check_value(row.get(first), kinds[first]):
            raise Refused(
                _("Every pair needs two verified values of the expected kinds.")
            )
        if omit_missing_second and second in row and row[second] is None:
            omitted += 1
            continue
        if not check_value(row.get(second), kinds[second]):
            raise Refused(
                _("Every pair needs two verified values of the expected kinds.")
            )
        values.append((row[first], row[second]))
    if not values:
        raise Refused(_("The earlier result does not contain any complete pairs."))
    if len(set(values)) != len(values):
        raise Refused(_("The earlier result contains duplicate pairs."))
    return values, omitted


async def query_bound_pairs(ctx, manifest, bindings, params):
    pair = manifest.pair_input
    table = manifest.data_inputs[pair.table]
    selected = check_pair_model(manifest, bindings, ctx.catalog)
    date_ref = selected[table.date_role]
    lookup = selected.pop(pair.date_lookup_role)
    model = date_ref.rsplit("/", 1)[0]
    period = params.get(table.period_parameter)
    check_whole_period(table, period)
    time = bound_time_scope(ctx, table, bindings, period)
    if not time.date_range or not ctx.scope.date_range:
        raise Refused(_("Paired rows need an explicit period inside the Run scope."))
    dates = time.date_range
    start, end = map(date.fromisoformat, dates)
    days = (end - start).days + 1
    if (
        not 1 <= days <= 31
        or dates[0] < ctx.scope.date_range[0]
        or dates[1] > ctx.scope.date_range[1]
    ):
        raise Refused(_("Choose at most thirty-one days within the Run scope."))
    if table.whole_period == "week" and days != 7:
        raise Refused(
            _("Paired rows configured for a week need exactly one full week.")
        )
    date_values = [
        (start + timedelta(days=offset)).strftime(
            "%Y%m%d" if pair.date_lookup_format == "yyyymmdd" else "%Y-%m-%d"
        )
        for offset in range(days)
    ]
    shared = [
        *ctx.scope.filters,
        *(
            Filter.model_validate(raw)
            for raw in params.get(table.filters_parameter, [])
        ),
    ]
    if any(ctx.obj(item.member).ref.rsplit("/", 1)[0] != model for item in shared):
        raise Refused(
            _(
                "The shared conditions must belong to the model selected for these pairs."
            )
        )
    types = {role: ctx.obj(ref).data_type for role, ref in selected.items()}
    pairs, omitted = _row_pairs(
        params.get(pair.parameter),
        pair.keys,
        types,
        omit_missing_second=pair.omit_missing_second,
    )
    roles = {name: [(name, ref)] for name, ref in selected.items()}
    measures = [
        ref
        for name, ref in selected.items()
        if table.columns.get(name) and table.columns[name].kind == "measure"
    ]
    dimensions = [ref for ref in selected.values() if ref not in measures]
    bound = min(
        pair.row_limit,
        ctx.execution_policy.max_result_rows if ctx.execution_policy else 50_000,
    )
    record = []
    line_keys = set()
    if table.input_contract:
        check_grain(
            table.input_contract, "aggregate", [pair.line_role], field=pair.table
        )
    for values in pairs:
        remaining = bound - len(record)
        if remaining < 1:
            raise Refused(_("The paired rows exceed the configured retrieval limit."))
        spec = DatasetSpec(
            grain="aggregate",
            measures=measures,
            dimensions=dimensions,
            time=time,
            filters=[
                *shared,
                Filter(member=lookup, operator="equals", values=date_values),
                *(
                    Filter(member=selected[role], operator="equals", values=[value])
                    for role, value in zip(pair.keys, values, strict=True)
                ),
            ],
            limit_rows=remaining + 1,
        )
        dataset = await ctx.dataset(
            spec,
            with_sql=ctx.provider.capabilities().compiled_sql,
            label=f"python:{pair.table}",
        )
        if (
            dataset.spec != spec
            or len(dataset.rows) > remaining
            or not dataset.provenance
            or not all(query.retrieval_complete is True for query in dataset.provenance)
        ):
            raise Refused(
                _("Complete retrieval was not established for every requested pair.")
            )
        rows = MethodData(dataset, roles).records()
        for row in rows:
            timestamp = time_key(row[table.date_role])
            line = row[pair.line_role]
            if (
                tuple(row[key] for key in pair.keys) != values
                or timestamp is None
                or not start <= timestamp.date() <= end
                or not check_value(line, types[pair.line_role])
                or line in line_keys
            ):
                raise Refused(
                    _(
                        "A retrieved row is outside its pair or period, or repeats an earlier row key."
                    )
                )
            line_keys.add(line)
        record.extend(rows)
    evidence = {
        "columns": list(selected),
        "semantic_refs": selected,
        "measures": [role for role, ref in selected.items() if ref in measures],
        "period": dates,
        "time_dimension": date_ref,
        "grain": "aggregate",
        "grain_keys": [pair.line_role],
        "retrieval_complete": True,
        "omitted_pairs": omitted,
        "filters": [item.model_dump(mode="json") for item in shared],
    }
    return (
        {pair.table: record},
        {pair.table: evidence},
        {
            pair.parameter: [
                dict(zip(pair.keys, values, strict=True)) for values in pairs
            ]
        },
    )
