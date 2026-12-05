"""The same reviewed code and Markdown remain available for inspection."""

from decision_layer.methods import Scope
from decision_layer.methods.source import capture_source
from tests.support.plain import METHODS, make_method, practice_session
from tests.support.sample_data import DATE, DATES, DIMENSION, METRIC


async def test_source_snapshot_recreates_actual_calculation(isolated_plain):
    source = capture_source(METHODS[0])
    files = {file.name: file.content for file in source.files}
    assert source.authoring_content == source.editor_content == files["method.py"]
    assert "def analyze" in files["method.py"]
    assert "practice_session" not in files["method.py"]
    assert "name: workshop.rank" in files["SKILL.md"]
    method = make_method("workshop.rank", files["method.py"])
    assert method.manifest == METHODS[0].manifest
    session = await practice_session()
    session.register(method)
    report = await session.run(method, value=METRIC, group=DIMENSION, scope=Scope(DATES, DATE))
    assert report.result.status == "success"
    assert [row["rank"] for row in report.result.primary.data] == [1, 2, 2]
