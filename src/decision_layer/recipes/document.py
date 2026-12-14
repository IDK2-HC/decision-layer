"""The readable Recipe step form (ADR-153) and its compiled execution form.

People write and read a step as what it asks of its Method:

    - id: orders
      method: example.order_concentration
      purpose: Attribute the increase for the three selected products by customer   # the instruction; @cube.member names a field
      uses: [sales]                 # the lines into this step: earlier results it reads
      fields:                       # the Method's data fields → semantic fields
        product: example_sales.product_code
      periods:                      # each data table → a period expression (ADR-156)
        orders: period
        baseline: period - 1
      conditions:                   # each condition group → conditions on its tables' queries
        filters:
          - from: sales             # values an earlier step chose
            top: 3
            label: Three products with higher sales and shipments
          - field: example_sales.channel
            operator: equals
            values: [B2B]
      options:                      # everything else the Method takes
        top_customers: 3
        threshold: {input: min_kg}  # asked when the Run starts

Whatever a step leaves empty, the AI connects when the Run reaches it (ADR-154,
`recipes/wiring.py`); a step with every required input written runs as written.

The engine executes the compiled form (`bindings` and `params`). Which parameter
holds a table's period or conditions comes from the Method manifest, so the readable
form never names those parameters except as condition group keys.
"""

from __future__ import annotations

from typing import Any

from ..core.ids import SemanticRef

READABLE = ("fields", "periods", "conditions", "options")


def _manifest(registry, step: dict):
    try:
        return registry.get(step["method"], step.get("method_version")).manifest
    except Exception:  # an uninstalled Method keeps its compiled form
        return None


def _shorten(value: Any, provider: str, instance: str) -> Any:
    if isinstance(value, str):
        try:
            ref = SemanticRef.parse(value)
        except Exception:
            return value
        return f"{ref.cube}.{ref.member}" if ref.provider == provider and ref.instance == instance else value
    if isinstance(value, list):
        return [_shorten(item, provider, instance) for item in value]
    if isinstance(value, dict):
        return {key: _shorten(item, provider, instance) for key, item in value.items()}
    return value


def _tables(manifest):
    """Data tables with their period and condition parameters."""
    periods = {name: spec.period_parameter for name, spec in manifest.data_inputs.items() if spec.period_parameter}
    groups: dict[str, list[str]] = {}
    for name, spec in manifest.data_inputs.items():
        if spec.filters_parameter:
            groups.setdefault(spec.filters_parameter, []).append(name)
    return periods, groups


def _first_selection(registry, steps: list[dict], step_id: str) -> str | None:
    source = next((step for step in steps if step.get("id") == step_id), None)
    manifest = source and _manifest(registry, source)
    return manifest.selection_outputs[0] if manifest and manifest.selection_outputs else None


def readable_step(step: dict, steps: list[dict], registry, provider: str, instance: str) -> dict:
    """Compiled step → readable step. Unknown Methods keep `bindings`/`params`."""
    manifest = _manifest(registry, step)
    head = {key: step[key] for key in ("id", "method", "method_version", "purpose", "purpose_context", "field_refs", "uses", "goal_ids") if step.get(key) is not None and (key in ("purpose", "field_refs") or step[key] not in ("", []))}
    if manifest is None or not manifest.data_inputs:
        out = dict(head)
        if step.get("bindings"):
            out["bindings"] = _shorten(step["bindings"], provider, instance)
        if step.get("params"):
            out["params"] = step["params"]
        return out
    params = dict(step.get("params") or {})
    period_params, groups = _tables(manifest)
    out: dict[str, Any] = {**head}
    if step.get("bindings"):
        out["fields"] = _shorten(step["bindings"], provider, instance)
    periods = {}
    for table, parameter in period_params.items():
        value = params.get(parameter)
        if isinstance(value, dict) and value.get("source") == "input":
            periods[table] = value["name"]
        elif isinstance(value, dict) and value.get("source") == "period":
            periods[table] = value["expression"]
        elif value is not None:
            periods[table] = value
    for parameter in set(period_params.values()):
        params.pop(parameter, None)
    if periods:
        out["periods"] = periods
    conditions = {}
    for group in groups:
        value = params.pop(group, None)
        items = value if isinstance(value, list) else [value] if value else []
        written = []
        for item in items:
            if isinstance(item, dict) and item.get("source") == "selection":
                written.append({"selection": item["name"]})
            elif isinstance(item, dict) and item.get("source") == "step" and item.get("project") == "filters":
                condition = {"from": item["step_id"], "top": item.get("count", 1) if item.get("select") == "top" else 1}
                if item.get("output") and item["output"] != _first_selection(registry, steps, item["step_id"]):
                    condition["output"] = item["output"]
                if item.get("label"):
                    condition["label"] = item["label"]
                written.append(condition)
            elif isinstance(item, dict) and "member" in item:
                condition = {"field": _shorten(item["member"], provider, instance), "operator": item.get("operator", "equals")}
                if item.get("values"):
                    condition["values"] = item["values"]
                written.append(condition)
            else:
                written.append(item)
        if written or value == []:
            conditions[group] = written
    if conditions:
        out["conditions"] = conditions
    options = {name: {"input": value["name"]} if isinstance(value, dict) and value.get("source") == "input" and set(value) == {"source", "name"}
               else {"period": value["expression"]} if isinstance(value, dict) and value.get("source") == "period" else value
               for name, value in params.items()}
    if options:
        out["options"] = options
    return out


def compiled_step(step: dict, steps: list[dict], registry, names: set[str] | frozenset = frozenset()) -> dict:
    """Readable step → compiled step (`bindings`/`params`). A compiled step passes through.

    A table's period is a Recipe input or legacy period name in `names`, otherwise a period expression.
    """
    if not any(key in step for key in READABLE):
        return step
    manifest = _manifest(registry, step)
    if manifest is None:
        raise ValueError(f"{step.get('id') or step.get('method')}: install the Method to read this step.")
    period_params, groups = _tables(manifest)
    out = {key: value for key, value in step.items() if key not in READABLE}
    out["bindings"] = dict(step.get("fields") or {})
    params: dict[str, Any] = {}
    for table, value in (step.get("periods") or {}).items():
        parameter = period_params.get(table)
        if not parameter:
            raise ValueError(f"{step.get('id')}: {table} is not a dated table of {manifest.name}.")
        from .periods import ref, valid
        if isinstance(value, str) and value in names:
            compiled = {"source": "input", "name": value}
        elif isinstance(value, str) and valid(value):
            compiled = ref(value)
        elif isinstance(value, str):
            raise ValueError(f"{step.get('id')}: {table} needs a period such as period, period - 1 or period - 8 .. period - 1.")
        else:
            compiled = value
        if parameter in params and params[parameter] != compiled:
            raise ValueError(f"{step.get('id')}: tables sharing {parameter} need the same period.")
        params[parameter] = compiled
    for group, items in (step.get("conditions") or {}).items():
        if group not in groups:
            raise ValueError(f"{step.get('id')}: {group} is not a condition group of {manifest.name}.")
        compiled_items = []
        for item in items or []:
            if isinstance(item, dict) and set(item) == {"selection"}:
                compiled_items.append({"source": "selection", "name": item["selection"]})
            elif isinstance(item, dict) and "from" in item:
                output = item.get("output") or _first_selection(registry, steps, item["from"]) or "ranked_groups"
                link = {"source": "step", "step_id": item["from"], "output": output, "select": "top",
                        "count": int(item.get("top", 1)), "project": "filters"}
                if item.get("label"):
                    link["label"] = item["label"]
                compiled_items.append(link)
            elif isinstance(item, dict) and "field" in item:
                compiled_items.append({"member": item["field"], "operator": item.get("operator", "equals"),
                                       **({"values": item["values"]} if item.get("values") else {})})
            else:
                compiled_items.append(item)
        # One earlier-step condition alone keeps the single-link form older Recipes use.
        only = compiled_items[0] if len(compiled_items) == 1 else None
        scalar = ((isinstance(only, dict) and only.get("source") in ("selection", "step"))
                  or (isinstance(only, str) and only.startswith("$")))
        params[group] = only if scalar else compiled_items
    for name, value in (step.get("options") or {}).items():
        params[name] = ({"source": "input", "name": value["input"]} if isinstance(value, dict) and set(value) == {"input"}
                        else {"source": "period", "expression": value["period"]} if isinstance(value, dict) and set(value) == {"period"} else value)
    out["params"] = params
    return out


ORDER = ("name", "version", "status", "space", "title", "description", "source_question", "routing", "mode",
         "evaluation_week", "periods", "inputs", "selections", "default_scope", "steps", "answer", "limits", "instructions")


def to_document(recipe, registry, provider: str, instance: str) -> dict:
    document = recipe.model_dump(mode="json", exclude_none=True)
    steps = document.get("steps") or []
    document["steps"] = [readable_step(step, steps, registry, provider, instance) for step in steps]
    if recipe.mode == "pipeline" and recipe.steps:
        # A pipeline's metric scope is derived from its steps on every read and save (ADR-152).
        scope = document.get("semantic_scope") or {}
        from .wiring import scope_fields
        fields = scope_fields(recipe.steps)
        for key in ("primary_metric", "related_metrics", "preferred_dimensions"):
            if key not in fields:
                scope.pop(key, None)
        for key in ("catalog_selections", "required_filters"):
            if not scope.get(key):
                scope.pop(key, None)
        if scope:
            document["semantic_scope"] = _shorten(scope, provider, instance)
        else:
            document.pop("semantic_scope", None)
    if document.get("default_scope"):
        document["default_scope"] = _shorten(document["default_scope"], provider, instance)
    for key in ("result_links", "allowed_methods", "guides", "validators", "origin_runs", "inputs", "periods", "selections", "method_parameters"):
        if document.get(key) in ([], {}):
            document.pop(key)
    # Empty AI routing hints are noise in the file; written ones stay visible to edit (ADR-171).
    routing = {key: value for key, value in (document.get("routing") or {}).items() if value}
    if routing:
        document["routing"] = routing
    else:
        document.pop("routing", None)
    if not document.get("title"):
        document.pop("title", None)
    ordered = {key: document.pop(key) for key in ORDER if key in document}
    return {**ordered, **document}


def compile_document(document: dict, registry) -> dict:
    document = dict(document)
    steps = list(document.get("steps") or [])
    names = frozenset([*(document.get("periods") or {}), *(document.get("inputs") or {})])
    document["steps"] = [compiled_step(dict(step), steps, registry, names) for step in steps]
    return document
