"""Recompute comparisons from cells in a direct-query Run."""

from decimal import Decimal, DecimalException, localcontext

from ..core.models import DirectCalculation, DirectCalculationRequest, DirectQueryCell, Run
from ..i18n import _
from ..methods import InvalidBinding


def calculate(run: Run, request: DirectCalculationRequest) -> DirectCalculation:
    if request.base.query_id == request.comparison.query_id or request.base.measure != request.comparison.measure:
        raise InvalidBinding(_("Compare the same measure from two recorded queries."))
    base = _value(run, request.base)
    comparison = _value(run, request.comparison)
    try:
        with localcontext(prec=28):
            difference = comparison - base
            if request.operation == "difference":
                formula, value = "comparison - base", difference
            else:
                if not base:
                    raise InvalidBinding(_("A percentage change requires a nonzero baseline."))
                formula = "(comparison - base) / base * 100"
                value = difference / base * 100
    except DecimalException as exc:
        raise InvalidBinding(_("The calculation is outside the supported numeric range.")) from exc
    return DirectCalculation(
        **request.model_dump(), formula=formula, value=value,
        base_value=base, comparison_value=comparison,
    )


def _value(run: Run, cell: DirectQueryCell) -> Decimal:
    record = next((item for item in run.direct_queries if item.id == cell.query_id), None)
    artifact = record.result.primary if record and record.result else None
    if artifact is None or cell.measure not in record.spec.measures or cell.row >= len(artifact.data):
        raise InvalidBinding(_("Select a measure and row from a successful query in this Run."))
    value = artifact.data[cell.row].get(cell.measure)
    if not isinstance(value, bool) and isinstance(value, (str, int, float, Decimal)):
        try:
            number = Decimal(str(value))
            if number.is_finite():
                return number
        except DecimalException:
            pass
    raise InvalidBinding(_("The recorded cell does not contain a finite number."))
