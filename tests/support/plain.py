"""Synthetic plain Methods using the same worker protocol as packaged execution."""

from decision_layer.core.models import DataInput, DatasetSpec, RoleSpec, TimeScope
from decision_layer.dev import MethodSession
from decision_layer.methods.plain import PlainPythonMethod, create_registration
from decision_layer.testing import FixtureProvider, QueryFixture
from tests.support.sample_data import DATE, DATES, DIMENSION, METRIC, fixture_provider

RANK_SOURCE = '''def analyze(data, descending=True):
    return data.assign(rank=data["value"].rank(method="min", ascending=not descending).astype(int))
'''

COMPARE_SOURCE = '''def analyze(current, previous):
    if set(current.group) != set(previous.group):
        raise ValueError("MISMATCHED_GROUPS", "Both periods must contain the same observed groups")
    joined = current.merge(previous, on="group", suffixes=("_current", "_previous"), validate="one_to_one")
    return joined.assign(change=joined.value_current - joined.value_previous)
'''


def rank_groups(data, descending=True):
    return data.assign(rank=data["value"].rank(method="min", ascending=not descending).astype(int))


def make_method(name, source=RANK_SOURCE, *, inputs=None, layout=None, requires_packages=None):
    from decision_layer.methods.isolated_worker import one_job

    signature = one_job({"source": source, "tables": {}, "options": {}, "timeout": 10, "mode": "check"})
    assert signature["ok"], signature
    version = "1.0.0"
    guide = f"---\nname: {name}\nversion: {version}\ndescription: Inspect observed values\n---\nInspect observed values.\n"
    contract = create_registration(
        source, name=name, version=version, label="Inspect values",
        description="Inspect observed values",
        parameters=signature["parameters"],
        data_inputs=inputs or {"data": named_input()},
    )
    if layout:
        contract.layout = layout
        if layout.ranked_output:
            contract.manifest.selection_outputs = [layout.ranked_output]
    if requires_packages:
        contract.manifest.requires_packages = requires_packages
    return PlainPythonMethod(source, guide, contract)


def named_input(**kwargs):
    return DataInput(columns={"value": RoleSpec(kind="measure"), "group": RoleSpec(kind="dimension")}, **kwargs)


def filtered_rank(name):
    # Legacy typed-Recipe tests exercise installed extension routing and read-back.
    method = make_method(name, inputs={"data": named_input(filters_parameter="selected_filters")})
    method.plain_authoring = False
    return method


METHODS = [
    make_method("workshop.rank"),
    make_method(
        "workshop.compare", COMPARE_SOURCE,
        inputs={"current": named_input(), "previous": named_input(period_parameter="baseline", period_role="comparison")},
    ),
]


async def practice_session(prior=None):
    query = DatasetSpec(
        grain="aggregate", measures=[METRIC], dimensions=[DIMENSION],
        time=TimeScope(dimension=DATE, date_range=DATES), limit_rows=50001,
    )
    baseline = query.model_copy(update={
        "time": TimeScope(dimension=DATE, date_range=("2026-08-01", "2026-08-31"))
    })

    class PracticeProvider(FixtureProvider):
        async def execute(self, spec, credentials, *, with_sql=False):
            fixture = next((item for item in self._queries if item.spec == spec), None)
            self.calls.append(spec.model_copy(deep=True))
            if fixture is None:
                raise AssertionError(f"Unexpected practice query: {spec.model_dump()}")
            provider = FixtureProvider(self.catalog, [fixture])
            dataset = await provider.execute(spec, credentials, with_sql=with_sql)
            dataset.provenance = [
                item.model_copy(update={"retrieval_complete": len(dataset.rows) < spec.limit_rows})
                for item in dataset.provenance
            ]
            return dataset

    return await MethodSession.fixture(PracticeProvider(fixture_provider().catalog, [
        QueryFixture(query, [[30, "A"], [20, "B"], [20, "C"]]),
        QueryFixture(baseline, prior if prior is not None else [[10, "A"], [25, "B"], [20, "C"]]),
    ]))
