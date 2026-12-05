"""Every authoring shape has independent canonical query and numerical expectations."""

import pytest
from tests.support.methods.run import run_scenario
from tests.support.methods.cases import scenarios


@pytest.mark.parametrize("scenario", scenarios(), ids=lambda item: item.name)
async def test_patterns(scenario):
    await run_scenario(scenario)
