from types import SimpleNamespace

import pytest

from decision_layer.core.models import DataInput, RoleSpec
from decision_layer.methods.context import Refused
from decision_layer.methods.function.inputs import query_inputs


COLUMNS = {"metric": RoleSpec(kind="measure")}
INPUTS = {"data": DataInput(columns=COLUMNS, require_complete=True)}


@pytest.mark.parametrize("complete", [False, None])
async def test_required_completeness_refuses_unknown_or_limited(complete):
    class Context:
        async def aggregate(self, **kwargs):
            return SimpleNamespace(records=lambda: [{"metric": 2}],
                dataset=SimpleNamespace(provenance=[SimpleNamespace(retrieval_complete=complete)]))

    with pytest.raises(Refused, match="Complete retrieval"):
        await query_inputs(Context(), INPUTS, COLUMNS, {"metric": "metric"}, {})
