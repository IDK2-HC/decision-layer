"""Project checked authoring evidence into one user-facing review."""

import re
from collections import Counter

from ..core.errors import DecisionLayerError
from ..i18n import _, get_locale
from .wiring import authored_instruction, fixed_parameters, short


_INTERNAL = re.compile(
    r"\b(?:cube|schema|yaml|json|sql|python|manifest|fingerprint|registry|namespace|api|"
    r"handoff|binding|semantic|param(?:eter)?s?|compiled|source|ref)\b",
    re.IGNORECASE,
)
_LABEL = re.compile(r"[\w \-()·%]{1,80}", re.UNICODE)


def business_label(label, default):
    label = (label or "").strip()
    if "_" in label or not _LABEL.fullmatch(label) or _INTERNAL.search(label):
        return default
    return label


def _purpose(step, by_ref, default):
    text = authored_instruction(step.purpose)
    aliases = {short(ref): business_label(obj.title, "") for ref, obj in by_ref.items()}
    text = re.sub(r"@[\w.]+", lambda match: aliases.get(match[0][1:], "") or "", text)
    sentence = re.split(r"(?<=[.!?])\s+|\n", text, maxsplit=1)[0].strip(" .!?")
    return business_label(sentence, default)


def _dates(value):
    if isinstance(value, (list, tuple)) and len(value) == 2 and all(
            isinstance(date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) for date in value):
        return " – ".join(value)
    return ""


def _settings(recipe, step, manifest, by_ref):
    settings = fixed_parameters(recipe, step) | step.params
    shown = []
    for name, value in settings.items():
        if isinstance(value, dict) and value.get("source") == "input":
            original = recipe.inputs.get(value.get("name"))
            if original is not None:
                value = original.default
        spec = manifest.parameters.get(name)
        if spec is None:
            continue
        if spec.type == "filters" and isinstance(value, list):
            for condition in value:
                if not isinstance(condition, dict) or condition.get("member") not in by_ref:
                    continue
                field = business_label(by_ref[condition["member"]].title, "")
                values = condition.get("values", [])
                if field and values and all(isinstance(item, str) and business_label(item, "") for item in values):
                    operator = condition.get("operator")
                    if operator == "equals":
                        shown.append(_("Only {field}: {values}", field=field, values=", ".join(values)))
                    elif operator == "notEquals":
                        shown.append(_("Exclude {field}: {values}", field=field, values=", ".join(values)))
        elif spec.type == "date_range" and (dates := _dates(value)):
            shown.append(f'{business_label(_(spec.label), _("Comparison period"))} {dates}')
        elif type(value) in {int, float} and (label := business_label(_(spec.label), "")):
            shown.append(f"{label} {value}")
    return shown


def _step_rows(recipe, registry, by_ref):
    rows = []
    uses = Counter(step.method for step in recipe.steps)
    for index, step in enumerate(recipe.steps, 1):
        placeholder = _("Step {number}", number=index)
        try:
            manifest = registry.get(step.method, step.method_version).manifest
        except DecisionLayerError:
            rows.append((placeholder, "—", _("Review the proposed analysis"), "—"))
            continue
        label = business_label(_(manifest.label), placeholder)
        refs = {ref for value in step.bindings.values() for ref in (value if isinstance(value, list) else [value])
                if isinstance(ref, str)}
        input_labels = [business_label(by_ref[ref].title, "") for ref in sorted(refs & by_ref.keys())]
        inputs = ", ".join(dict.fromkeys(filter(None, input_labels))) or "—"
        outputs = [business_label(spec.label, "") for spec in manifest.result_ports.values()]
        summary = business_label(_(manifest.description).split(". ", 1)[0].rstrip("."), _("Review the proposed analysis"))
        work = _purpose(step, by_ref, summary)
        if uses[step.method] > 1:
            label = work if work != summary else f"{placeholder} · {label}"
        if settings := _settings(recipe, step, manifest, by_ref):
            inputs = ", ".join([*([] if inputs == "—" else [inputs]), *settings])
        rows.append((label, inputs, work, ", ".join(dict.fromkeys(filter(None, outputs))) or _("Step results")))
    return rows


def _flow(rows, edges, style, status):
    if style == "mermaid" and status == "valid":
        nodes = [f'  n{index}["{label}"]' for index, (label, *rest) in enumerate(rows, 1)]
        connects = [f"  n{source} --> n{target}" for source, target in edges]
        return "\n".join(["```mermaid", "flowchart TD", *nodes, *connects, "```"])
    names = [f"{index}. {row[0]}" for index, row in enumerate(rows, 1)]
    # Three to five compact lines for multi-step text flows, with each step named once.
    per_line = max(1, (len(names) + 3) // 4)
    lines = [" · ".join(names[index:index + per_line]) for index in range(0, len(names), per_line)]
    if edges and status == "valid":
        lines.append(_("Confirmed links: {links}", links=", ".join(f"{source} → {target}" for source, target in edges)))
    return "  \n".join(lines)


def _next(req, status, diagnostics, base, lines, saved):
    if status != "valid":
        first = diagnostics[0]["code"]
        if first in {"RECIPE_INPUT_REQUIRED", "RECIPE_PERIOD_REQUIRED"}:
            lines.append(_("Needs confirmation · A required input or period is missing."))
            return _("Which input value or analysis period should we use?")
        if first in {"BINDING_REQUIRED", "BINDING_AMBIGUOUS", "HANDOFF_INPUT_UNRESOLVED", "REQUIRED_INPUT_UNRESOLVED"}:
            lines.append(_("Needs confirmation · How to match the two sets of records is still open."))
            return _("Which field should we use to match the records in both datasets?")
        if first in {"SCOPE_FIELDS_UNAVAILABLE", "METHOD_FIELDS_UNAVAILABLE", "MEMBER_UNAVAILABLE", "RECIPE_DRIFT"}:
            lines.append(_("On hold · A required field or date is unavailable."))
            return _("Should I draft a request for the person who owns the data?")
        lines.append(_("On hold · The proposed analysis needs another check."))
        return _("Should I continue after correcting the reported issue?")
    lines.append(_("Preflight complete"))
    if saved:
        return _("Shall we review the published procedure?")
    if req.phase == "before_save":
        lines.append(_("Checked copy · {methods} tools and {recipes} procedures · Open source on request",
                       methods=len(req.methods), recipes=int(req.recipe is not None)))
        return _("Save this exact reviewed copy to the team?")
    if base:
        return _("Shall we go ahead with this change?")
    return _("Does this analysis flow look right?")


def render_review(req, status, diagnostics, registry, definitions, base, compiled, by_ref, *, saved=False):
    recipe = compiled or req.recipe
    if recipe:
        rows = _step_rows(recipe, registry, by_ref)
    else:
        by_index = {index: method.manifest for index, state, method, sha in definitions.values()}
        rows = []
        for index in range(1, len(req.methods) + 1):
            manifest = by_index.get(index)
            fallback = _("Step {number}", number=index)
            rows.append((business_label(_(manifest.label), fallback) if manifest else fallback, "—",
                         business_label(_(manifest.description), _("Review the proposed analysis"))
                         if manifest else _("Review the proposed analysis"), "—"))
    edges = []
    if status == "valid" and compiled:
        numbers = {step.id: index for index, step in enumerate(compiled.steps, 1)}
        edges = sorted({(numbers[item.from_step_id], numbers[item.to_step_id]) for item in compiled.compiled_plan.handoffs})
        for source, target in edges:
            label, inputs, work, outputs = rows[target - 1]
            received = _("Result from {step}", step=rows[source - 1][0])
            rows[target - 1] = label, received if inputs == "—" else f"{inputs}, {received}", work, outputs
    lines = []
    if req.scope and (dates := _dates(req.scope.confirmed_dates())):
        lines.append(_("Sample evaluation period {dates}", dates=dates))
    elif recipe and recipe.evaluation_week:
        lines.append(_("Evaluation period is determined when the analysis starts."))
    if recipe:
        for name, spec in recipe.inputs.items():
            label = business_label(_(spec.label), "")
            if not label:
                continue
            saved_value = spec.default
            sample_value = req.scope.inputs.get(name) if req.scope else None
            if type(saved_value) in {int, float} or (saved_value := _dates(saved_value)):
                lines.append(_("Saved default · {label} {value}", label=label, value=saved_value))
            if sample_value != spec.default and (type(sample_value) in {int, float} or (sample_value := _dates(sample_value))):
                lines.append(_("Sample input · {label} {value}", label=label, value=sample_value))
    if status != "valid":
        for diagnostic in diagnostics:
            index = diagnostic.get("method")
            code = diagnostic["code"]
            if index and code == "METHOD_NAME_INVALID":
                lines.append(_("Tool {number} · Correct its registered name.", number=index))
            elif index and code == "METHOD_COMPARISON_INVALID":
                lines.append(_("Tool {number} · Specify the comparison dates it requires.", number=index))
            elif index and diagnostic.get("path") == "header.version":
                lines.append(_("Tool {number} · Set its version to match the publication copy.", number=index))
            elif index and code in {"METHOD_SYNTAX_INVALID", "METHOD_SOURCE_INVALID", "METHOD_DECLARATION_INVALID"}:
                lines.append(_("Tool {number} · Correct its procedure declaration.", number=index))
    question = _next(req, status, diagnostics, base, lines, saved)
    if status == "valid" and base and compiled:
        before = _step_rows(base, registry, by_ref)
        changed = [index for index, (old, new) in enumerate(zip(base.steps, compiled.steps), 1) if old != new]
        if changed:
            lines.append(_("Before → after · Review updated steps {steps}.", steps=", ".join(map(str, changed))))
            for index in changed:
                old, new = before[index - 1], rows[index - 1]
                lines.append(_("Step {number} · Before: {before} → After: {after}", number=index,
                               before=" · ".join(old[:3]), after=" · ".join(new[:3])))
        if len(before) != len(rows):
            lines.append(_("Steps before → after: {before} → {after}", before=len(before), after=len(rows)))
        inputs = [(spec, base.inputs[name].default) for name, spec in compiled.inputs.items()
                  if name in base.inputs and base.inputs[name].default != spec.default]
        for spec, previous in inputs:
            label = business_label(_(spec.label), "")
            if label and type(previous) in {int, float} and type(spec.default) in {int, float}:
                lines.append(_("{label} · Before {before} → after {after}", label=label,
                               before=previous, after=spec.default))
        if len(before) == len(rows) and not changed and not inputs:
            lines.append(_("Review the updated procedure and its checked inputs."))
    headers = [_("Stage"), _("Receives"), _("Work"), _("Keeps")]
    table = ["| " + " | ".join(headers) + " |", "| --- | --- | --- | --- |"]
    table.extend("| " + " | ".join(row) + " |" for row in rows)
    return {"markdown": "\n\n".join([_flow(rows, edges, req.format, status),
                                      "\n".join([*lines, "", *table]), question]),
            "question": question, "locale": get_locale()}
