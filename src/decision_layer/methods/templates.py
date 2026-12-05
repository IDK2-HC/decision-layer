"""Starting files for Methods created in the Web. They are ordinary assets, not special cases."""

import json

from ..i18n import _

SKILL = """---
name: {name}
version: 0.1.0
label: {yaml_label}
description: {yaml_description}
query_execution: true
---
# {label}

{instructions}
"""

PYTHON = '''"""{description}"""

from decision_layer.core.models import Filter, SelectionCandidate, SelectionCondition, SelectionOutput
from decision_layer.methods import Column, DataInput, python_method
from decision_layer.methods.context import Refused
from decision_layer.methods.output import Table


def {function}(rows):
    """{description}"""
    if rows.empty:
        raise Refused({empty})
    ranked = rows.sort_values(["value", "group"], ascending=[False, True]).head(10)
    output = Table(
        [{{{group_heading}: str(row.group), {value_heading}: float(row.value)}} for row in ranked.itertuples(index=False)],
        title="{label}",
    )
    # The next Recipe step can narrow its query to these groups.
    member = rows.attrs["semantic_refs"]["group"]
    inherited = [Filter.model_validate(raw) for raw in rows.attrs.get("filters", [])]
    output.selections = {{"top_groups": SelectionOutput(
        complete=True, rank_by="value", direction="desc", candidates=[
            SelectionCandidate(
                path=[SelectionCondition(member=member, value=row.group)],
                filters=[*inherited, Filter(member=member, operator="equals", values=[row.group])],
                score=float(row.value),
            )
            for row in ranked.itertuples(index=False)
        ],
    )}}
    return output


METHOD = python_method({function}, name="{name}", version="0.1.0", label="{label}", inputs={{
    "rows": DataInput(columns={{
        "group": Column(source="dimension", label={group_label}),
        "value": Column(source="measure", dtype="number", label={value_label}),
    }}, filters_parameter="filters", require_complete=True),
}}, selection_outputs=["top_groups"])
METHODS = [METHOD]
'''


def starting_file(implementation: str, name: str, label: str, description: str) -> str:
    def clean(text: str) -> str:
        return " ".join(text.replace('"', "'").split())
    values = {"name": name, "label": clean(label), "description": clean(description), "function": name.split(".")[-1]}
    if implementation == "skill":
        return SKILL.format(
            **values, yaml_label=json.dumps(label, ensure_ascii=False),
            yaml_description=json.dumps(description, ensure_ascii=False),
            instructions=_("Write what this step checks, in order. Use @ in the Recipe to connect the measures and dimensions it queries.\n\n1. Query the connected measure by the breakdown the question needs.\n2. Identify the largest changes and cite the query rows that support them.\n3. If a later step needs a group, select one from the query results.\n4. Summarize only what the observations support. Do not claim a cause."),
        )
    return PYTHON.format(
        **values,
        empty=repr(_("No rows were returned.")),
        group_heading=repr(_("Group")),
        value_heading=repr(_("Value")),
        group_label=repr(_("Category to compare")),
        value_label=repr(_("Measure to rank")),
    )


def plain_python() -> str:
    return 'def analyze(data):\n    """Sort the observed values."""\n    return data.sort_values("value", ascending=False, kind="stable")\n'


def plain_guide(name: str, label: str, description: str) -> str:
    return (f'---\nname: {name}\nversion: 0.1.0\nlabel: {json.dumps(label, ensure_ascii=False)}\n'
            f'description: {json.dumps(description, ensure_ascii=False)}\n---\n# {label}\n\n{description}\n')
