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

def starting_file(implementation: str, name: str, label: str, description: str) -> str:
    if implementation == "python":
        return plain_python()
    return SKILL.format(
        name=name, label=" ".join(label.split()), yaml_label=json.dumps(label, ensure_ascii=False),
        yaml_description=json.dumps(description, ensure_ascii=False),
        instructions=_("Write what this step checks, in order. Use @ in the Recipe to connect the measures and dimensions it queries.\n\n1. Query the connected measure by the breakdown the question needs.\n2. Identify the largest changes and cite the query rows that support them.\n3. If a later step needs a group, select one from the query results.\n4. Summarize only what the observations support. Do not claim a cause."),
    )


def plain_python() -> str:
    return 'def analyze(data):\n    """Sort the observed values."""\n    return data.sort_values("value", ascending=False, kind="stable")\n'


def plain_guide(name: str, label: str, description: str) -> str:
    return (f'---\nname: {name}\nversion: 0.1.0\nlabel: {json.dumps(label, ensure_ascii=False)}\n'
            f'description: {json.dumps(description, ensure_ascii=False)}\n---\n# {label}\n\n{description}\n')
