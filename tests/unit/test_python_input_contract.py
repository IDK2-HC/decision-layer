"""The ordinary authoring path must preserve data safety and pinned analyses."""
import json
import ast
import pytest

from decision_layer.core.models import DataInput, DatasetSpec, RoleSpec, TimeScope
from decision_layer.methods import InvalidBinding, Scope, registry
from decision_layer.methods.plain import PlainPythonMethod
from decision_layer.methods.source import capture_source
from decision_layer.dev import MethodSession
from decision_layer.testing import FixtureProvider, QueryFixture
from tests.support.plain import make_method, practice_session
from tests.support.sample_data import METRIC, DIMENSION, DATES, DATE as TIME
from tests.support.methods.cases import catalog, M, TREAT, BASELINE, UNIT, DATE, FEB


@pytest.mark.parametrize('name', ['stats.binary_matching', 'stats.regression_adjustment'])
def test_default_statistical_authoring_is_a_real_ordinary_function(name):
    method = registry.get(name)
    assert isinstance(method, PlainPythonMethod)
    assert method.manifest.version == "2.2.0"
    source = capture_source(method)
    function = next(node for node in ast.parse(source.editor_content).body
                    if isinstance(node, ast.FunctionDef) and node.name == "analyze")
    assert [arg.arg for arg in function.args.args] == ["data"]
    assert "python_method" not in source.editor_content
    assert {file.name for file in source.files} == {"method.py", "SKILL.md"}
    with pytest.raises(InvalidBinding):
        registry.get(name, "2.1.0")


async def native_trial(name, bindings=None):
    import numpy as np
    x = np.tile(np.linspace(-1, 1, 100), 2)
    treatment = np.repeat([0, 1], 100)
    rows = [[float(3*x[i]+2*treatment[i]), int(treatment[i]), float(x[i]), str(i)] for i in range(200)]
    spec = DatasetSpec(grain='entity', measures=[M], dimensions=[TREAT, BASELINE], entity=UNIT,
        time=TimeScope(dimension=DATE, date_range=FEB), limit_rows=50001)
    provider = FixtureProvider(catalog(), [QueryFixture(spec, rows)])
    session = await MethodSession.fixture(provider)
    method = registry.get(name)
    session.register(method)
    return await session.run(name, scope=Scope(FEB, DATE),
        **(bindings or dict(outcome=M, treatment=TREAT, confounders=[BASELINE], entity_id=UNIT)))


@pytest.mark.parametrize('name', ['stats.binary_matching', 'stats.regression_adjustment'])
async def test_current_calculations_preserve_known_answer_and_query_evidence(name, isolated_plain):
    trial = await native_trial(name)
    assert trial.result.status == 'success'
    assert trial.result.primary.data['value'] == pytest.approx(2)
    assert trial.result.primary.data['causal_claim'] == 'not_established'
    assert trial.result.provides == (['matched_comparison'] if name.endswith('matching') else [])
    assert len(trial.attempts) == 1
    mapping = json.loads(trial.result.provenance.runtime['python.resolved_inputs'])['data']
    assert mapping['semantic_refs']['confounders_0'] == BASELINE
    assert mapping['grain'] == 'entity'
    assert trial.result.provenance.runtime['python.function_sha256'] != 'unavailable'


async def test_single_ref_for_list_role_still_produces_stable_columns(isolated_plain):
    trial = await native_trial('stats.binary_matching', bindings={
        'outcome': [M], 'treatment': TREAT, 'confounders': BASELINE, 'entity_id': UNIT})
    assert trial.result.status == 'success'
    assert trial.result.primary.data['value'] == pytest.approx(2)


async def test_missing_binding_does_not_query_or_guess():
    from tests.support.plain import practice_session, METHODS
    from tests.support.sample_data import METRIC, DATES, DATE as TIME
    session = await practice_session()
    session.register(METHODS[0])
    with pytest.raises(InvalidBinding, match='group'):
        await session.run(METHODS[0], value=METRIC, scope=Scope(DATES, TIME))
    assert session.provider.calls == []


async def test_mixed_measure_is_checked_before_calculation(isolated_plain):
    from tests.support.methods.cases import RATE

    columns = {"observation": RoleSpec(kind="entity"), "outcome": RoleSpec(kind="measure"),
               "treatment": RoleSpec(kind="dimension", accepted_kinds=["dimension", "measure"])}
    method = make_method("test.mixed", "def analyze(data):\n    raise AssertionError('Must not execute')\n",
                         inputs={"data": DataInput(entity="observation", columns=columns)})
    spec = DatasetSpec(grain="entity", entity=UNIT, measures=[M, RATE],
        time=TimeScope(dimension=DATE, date_range=FEB), limit_rows=50001)
    session = await MethodSession.fixture(FixtureProvider(catalog(), [QueryFixture(spec, [[3, float("nan"), "a"]])]))
    session.register(method)
    result = (await session.run(method, outcome=M, treatment=RATE, observation=UNIT, scope=Scope(FEB, DATE))).result
    assert result.status == "refused" and result.primary is None
    assert any(check.code == "FINITE_MEASURES" and check.status == "fail" for check in result.validation)


def test_compatibility_choices_remain_explicit_only():
    public = {m.name for m in registry.manifests()}
    for name in ('query.aggregate','query.trend','query.drilldown','query.peer_comparison','causal.cem'):
        assert name not in public
        with pytest.raises(InvalidBinding):
            registry.get(name)


async def test_ordinary_worker_preserves_library_warnings(isolated_plain):
    source = "import warnings\ndef analyze(data):\n    warnings.warn('Library diagnostic retained', RuntimeWarning)\n    return data\n"
    session = await practice_session()
    method = make_method("test.warnings", source)
    session.register(method)
    report = await session.run(method, value=METRIC, group=DIMENSION, scope=Scope(DATES, TIME))
    assert "Library diagnostic retained" in report.result.warnings
    assert report.result.primary.data[0]["value"] == 30
