"""Periods a step reads, written as expressions over the period the Run was asked about (ADR-157).

    periods:                      # in a step: each dated table → an expression
      current:  period            # the question's period (this week, last week, November, …)
      baseline: period - 1        # the same length just before; the month before for a whole month
      history:  before 8w         # the 8 weeks just before the period
      snapshot: today

The Recipe never fixes the period or its unit: the question does, per Run. Offsets count the
period's own length, or calendar months when it is one or more whole months. Steps store
`{source: period, expression}`; the server computes the dates, so a pinned step keeps the
rule, not last week's dates. Whether a Method needs whole weeks is the Method's declaration
(`DataInput.whole_period`), not the Recipe's.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

from ..i18n import _

_POINT = r"period\s*(?:([+-])\s*(\d{1,3}))?"
EXPRESSION = re.compile(rf"^\s*(?:today|before\s+(\d{{1,3}})w|{_POINT}(?:\s*\.\.\s*{_POINT})?)\s*$")


def valid(expression: str) -> bool:
    return bool(EXPRESSION.fullmatch(expression))


def aligned(first: date, last: date, unit: str) -> bool:
    if unit == "month":
        return first.day == 1 and last == _month_end(first)
    return first.weekday() == 0 and (last - first).days == 6


def _month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _whole_months(first: date, last: date) -> int:
    """Number of calendar months the period covers exactly, or 0."""
    if first.day != 1 or last != _month_end(last):
        return 0
    return (last.year * 12 + last.month) - (first.year * 12 + first.month) + 1


def _shift(first: date, last: date, offset: int) -> tuple[date, date]:
    months = _whole_months(first, last)
    if months:
        start = _add_months(first, offset * months)
        return start, _month_end(_add_months(start, months - 1))
    days = (last - first).days + 1
    return first + timedelta(days=offset * days), last + timedelta(days=offset * days)


def _offset(sign: str | None, number: str | None) -> int:
    return 0 if not number else (-int(number) if sign == "-" else int(number))


def resolve(expression: str, first: date, last: date, unit: str | None = None, today: date | None = None) -> tuple[date, date]:
    """Dates of an expression for a period. `unit` is accepted for Run snapshots taken before ADR-157."""
    match = EXPRESSION.fullmatch(expression)
    if not match:
        raise ValueError(_("Invalid period expression: {expression}", expression=expression))
    if expression.strip() == "today":
        today = today or _today()
        return today, today
    weeks, sign_a, num_a, sign_b, num_b = match.groups()
    if weeks:
        return first - timedelta(weeks=int(weeks)), first - timedelta(days=1)
    start = _shift(first, last, _offset(sign_a, num_a))
    if ".." not in expression:
        return start
    end = _shift(first, last, _offset(sign_b, num_b))
    if end[1] < start[0]:
        raise ValueError(_("The period expression ends before it begins: {expression}", expression=expression))
    return start[0], end[1]


def describe(expression: str, unit: str | None = None) -> str:
    """Localized description for people and agents."""
    match = EXPRESSION.fullmatch(expression)
    if not match:
        return expression
    if expression.strip() == "today":
        return _("Day of the Run")
    weeks, sign_a, num_a, sign_b, num_b = match.groups()
    if weeks:
        return _("Previous {weeks} weeks", weeks=int(weeks))
    a, b = _offset(sign_a, num_a), _offset(sign_b, num_b)
    if ".." not in expression:
        if a == 0:
            return _("Run period")
        if a == -1:
            return _("Previous period")
        if a == 1:
            return _("Next period")
        if a < 0:
            return _("{count} periods earlier", count=abs(a))
        return _("{count} periods later", count=a)
    if b == -1 and a < 0:
        return _("Previous {count} periods", count=abs(a))
    return _("Period offsets {start} to {end}", start=f"{a:+d}", end=f"{b:+d}")


def is_ref(value) -> bool:
    return isinstance(value, dict) and value.get("source") == "period"


def ref(expression: str) -> dict:
    return {"source": "period", "expression": expression.strip()}


def relative(expression: str) -> bool:
    """Anything but the Run's own period and the run day."""
    return expression.strip() not in ("period", "today")


def _today() -> date:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Asia/Seoul")).date()


def for_run(expression: str, resolution: dict, scope: dict) -> list[str]:
    """Dates of an expression for one Run: the period it was asked about, or its own date range."""
    if not valid(expression):
        raise ValueError(_("Invalid period expression: {expression}", expression=expression))
    today = date.fromisoformat(resolution["today"]) if resolution.get("today") else _today()
    period = resolution.get("evaluation_week") or scope.get("date_range")
    if expression.strip() == "today":
        return [today.isoformat(), today.isoformat()]
    if not period:
        raise ValueError(_("This Run has no analysis period. Set the period from the question in the Run scope."))
    first, last = map(date.fromisoformat, period)
    start, end = resolve(expression, first, last, today=today)
    return [start.isoformat(), end.isoformat()]


COMMON = ["period", "period - 1", "before 4w", "before 8w", "before 12w", "period + 1", "today"]


def common(unit: str | None = None) -> list[str]:
    """Expressions offered to people and agents; any other valid expression works too."""
    return list(COMMON)


def matching(dates, resolution: dict, scope: dict, unit: str | None = None) -> str | None:
    """The expression whose dates equal a literal range, so a recorded choice stays a rule."""
    if not isinstance(dates, (list, tuple)) or len(dates) != 2:
        return None
    pool = COMMON + [f"period - {n}" for n in range(2, 14)] + [f"before {n}w" for n in range(1, 27)] \
        + [f"period - {n} .. period - 1" for n in range(2, 14)]
    for expression in dict.fromkeys(pool):
        try:
            if for_run(expression, resolution, scope) == [str(dates[0]), str(dates[1])]:
                return expression
        except ValueError:
            continue
    return None


def _inline(value, names: dict[str, str]):
    if isinstance(value, dict):
        if value.get("source") == "input" and value.get("name") in names and set(value) <= {"source", "name"}:
            return ref(names[value["name"]])
        return {key: _inline(item, names) for key, item in value.items()}
    if isinstance(value, list):
        return [_inline(item, names) for item in value]
    return value


_WEEKS = re.compile(r"^\s*period\s*-\s*(\d{1,3})\s*\.\.\s*period\s*-\s*1\s*$")


def _weeks(value):
    if is_ref(value) and _WEEKS.match(value.get("expression", "")):
        return ref(f"before {int(_WEEKS.match(value['expression']).group(1))}w")
    if isinstance(value, dict):
        return {key: _weeks(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_weeks(item) for item in value]
    return value


def inline(recipe):
    """Named periods become expressions in the steps; a pipeline keeps no Recipe-wide date (ADR-156).

    Each cube's own declared date counts its data, so mixed-source steps need no override.
    """
    update = {}
    steps = recipe.steps
    if recipe.periods and recipe.mode == "pipeline":
        steps = [step.model_copy(update={"params": _inline(step.params, recipe.periods)}) for step in steps]
        update["periods"] = {}
    if recipe.mode == "pipeline" and recipe.evaluation_week and not recipe.evaluation_week.history_parameter:
        # The question sets the period; Methods declare whole weeks (ADR-157). Under a weekly unit
        # "period - N .. period - 1" meant the N weeks before, which is now written "before Nw".
        if (recipe.evaluation_week.unit or "week") == "week":
            steps = [step.model_copy(update={"params": _weeks(step.params)}) for step in steps]
        update["evaluation_week"] = None
    if steps is not recipe.steps:
        update["steps"] = steps
    scope = recipe.default_scope
    if recipe.mode == "pipeline" and scope and scope.time_dimension:
        rest = scope.model_copy(update={"time_dimension": None})
        update["default_scope"] = rest if rest.model_dump(exclude_none=True, exclude_defaults=True) else None
    return recipe.model_copy(update=update) if update else recipe
