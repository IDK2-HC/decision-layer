"""A ranked Python result can drive a scoped query Skill and two later Python stages."""

import pytest

from decision_layer.core.models import (
    CallerInfo, DataInput, DatasetSpec, Filter, MethodManifest, ParamSpec, PlanStep, Recipe,
    ResultPort, RoleSpec, TimeScope,
)
from decision_layer.methods import InvalidBinding, registry
from decision_layer.methods.plain import ResultLayout
from tests.support.plain import make_method
from decision_layer.methods.base import Method
from decision_layer.methods.output import Table
from decision_layer.methods.skills import SkillMethod
from decision_layer.recipes.loader import RecipeStore
from decision_layer.runs.engine import RunEngine
from decision_layer.runs.skills import SkillFinishRequest, SkillQueryRequest
from decision_layer.runs.store import MemoryRunStore
from tests.support.semantic import AMOUNT, CAT, CHANNEL, CREDS, DT, Q2, Q3, SELLER, FakeProvider


class CompleteQueryProvider(FakeProvider):
    async def execute(self, spec, credentials, *, with_sql=False):
        result = await super().execute(spec, credentials, with_sql=with_sql)
        result.provenance = [item.model_copy(update={"retrieval_complete": True}) for item in result.provenance]
        return result


RANK_SOURCE = """def analyze(data):
    items = data.sort_values("amount", ascending=False)
    return {
        "rows": items,
        "ranking": [{"group": row.product, "change": row.amount} for row in items.itertuples(index=False)],
    }
"""

DRIVERS_SOURCE = """def analyze(data):
    best = data.sort_values("amount", ascending=False).drop_duplicates(subset=["product"])
    return {"rows": best[["product", "customer"]]}
"""


class PairReview(Method):
    manifest = MethodManifest(
        name="test.pair_review", version="1.0.0", description="Review the received product and customer pairs",
        kind="query", execution="semantic_pushdown", outputs=["table"], roles={},
        parameters={"targets": ParamSpec(type="table", required=True, result_port="drivers")},
    )

    async def run(self, ctx, bindings, params):
        return Table(params["targets"])


QUALIFY = """---
name: test.qualify_products
version: 1.0.0
description: Compare the groups for selected products.
query_execution: true
require_matched_comparison: true
roles:
  metric: {kind: measure}
  product: {kind: dimension}
  group: {kind: dimension}
parameters:
  candidate_filters: {type: filters, required: true, semantic_role: product}
  comparison: {type: date_range, required: true}
outputs:
  qualified_products:
    label: Qualified products
    keys: {product: Product, group: Group}
    columns: {evidence: null}
---
Look up the candidate products, then compare their complete groups across the two periods.
"""


def setup(tmp_path, cube_meta):
    own = registry.copy()
    amount = RoleSpec(kind="measure", data_type="number")
    product = RoleSpec(kind="dimension")
    rank = make_method(
        "test.rank_meeting_products", RANK_SOURCE,
        inputs={"data": DataInput(columns={"amount": amount, "product": product})},
        layout=ResultLayout(title="Rank products", keys={"product": "product"},
                            ranked_output="increases", ranking_role="product", ranking_input="data"),
    )
    rank.plain_authoring = False
    own.register(rank)
    own.register(SkillMethod(QUALIFY))
    trace = make_method(
        "test.trace_drivers", DRIVERS_SOURCE,
        inputs={"data": DataInput(columns={"amount": amount, "product": product, "customer": RoleSpec(kind="dimension")},
                                  filters_parameter="filters")},
        layout=ResultLayout(title="Customer drivers", keys={"product": "product", "customer": "customer"}),
    )
    trace.manifest.parameters["filters"].result_port = "qualified_products"
    trace.manifest.parameters["filters"].semantic_role = "product"
    trace.manifest.result_ports["drivers"] = ResultPort(path="primary.data", label="Customer drivers", type="table")
    trace.plain_authoring = False
    own.register(trace)
    own.register(PairReview())
    recipe = Recipe(name="test-mixed-meeting", version="1.0.0", description="Qualified groups and customer review",
                    mode="pipeline", semantic_scope={"primary_metric": AMOUNT}, steps=[
        PlanStep(id="rank", method="test.rank_meeting_products", purpose="Rank eligible products.",
                 bindings={"amount": AMOUNT, "product": CAT}),
        PlanStep(id="qualify", method="test.qualify_products", purpose="Investigate the leading product's group.",
                 bindings={"metric": AMOUNT, "product": CAT, "group": CHANNEL}, params={"comparison": Q2}),
        PlanStep(id="trace", method="test.trace_drivers", purpose="Trace customers for the qualified products.",
                 bindings={"amount": AMOUNT, "product": CAT, "customer": SELLER}),
        PlanStep(id="price", method="test.pair_review", purpose="Review the actual product and customer pairs."),
    ])
    store = RecipeStore(tmp_path, "cube", "local", registry=own)
    store.save(recipe, None)
    return RunEngine(CompleteQueryProvider(cube_meta), store, MemoryRunStore(), registry=own), recipe.name


async def test_mixed_pipeline_hands_verified_candidate_rows_and_pairs_forward(tmp_path, cube_meta, isolated_plain):
    from decision_layer.core.models import AgentSelectionChoice

    engine, recipe = setup(tmp_path, cube_meta)
    caller = CallerInfo(subject="analyst")
    inherited = Filter(member=SELLER, operator="notEquals", values=["S99"])
    try:
        run = await engine.start(CREDS, caller, recipe=recipe, question="Prepare the sales meeting",
                                 scope={"date_range": Q3, "time_dimension": DT, "filters": [inherited.model_dump()]})
        assert run.awaiting_wiring["step_id"] == "qualify" and run.active_skill_step is None
        key, preview = next(iter(run.awaiting_wiring["selections"].items()))
        assert preview["step_id"] == "rank" and preview["candidates"][0]["path"] == [{"member": CAT, "value": "B"}]
        reason = "Check the leading ranked product and explain its group."
        run, _ = await engine.step(CREDS, caller, run.id, PlanStep(id="qualify", method="test.qualify_products"),
                                   selection_choices={key: AgentSelectionChoice(ranks=[1], reason=reason)})
        assert run.active_skill_step == "qualify"
        candidate = Filter(member=CAT, operator="equals", values=["B"])

        def request(query_id, dimensions, filters, period=Q3, role="current"):
            return SkillQueryRequest(id=query_id, purpose=query_id, period_role=role, spec=DatasetSpec(
                grain="aggregate", measures=[AMOUNT], dimensions=dimensions, filters=[inherited, *filters],
                time=TimeScope(dimension=DT, date_range=period), limit_rows=50,
            ))

        for query in (
            request("unscoped_lookup", [CAT, CHANNEL], []),
            request("current_group", [CHANNEL], [Filter(member=CHANNEL, operator="equals", values=["app"])]),
            request("previous_group", [CHANNEL], [Filter(member=CHANNEL, operator="equals", values=["app"])], Q2, "comparison"),
        ):
            _, recorded = await engine.skill_query(CREDS, caller, run.id, "qualify", query)
            assert recorded.status == "success", recorded.error
        finish = SkillFinishRequest(reason="The candidate was mapped and its whole group compared.", outputs={
            "qualified_products": {"fields": {"product": CAT, "group": CHANNEL},
                                   "rows": [{"product": "B", "group": "app", "evidence": "Observed group membership"}]},
        })
        with pytest.raises(InvalidBinding, match="complete scoped lookup"):
            await engine.finish_skill(CREDS, caller, run.id, "qualify", finish)
        _, lookup = await engine.skill_query(CREDS, caller, run.id, "qualify", request("lookup", [CAT, CHANNEL], [candidate]))
        assert lookup.status == "success" and lookup.result.provenance.queries[0].retrieval_complete is True

        done = await engine.finish_skill(CREDS, caller, run.id, "qualify", finish)
        assert done.status == "completed" and done.recipe_invocation.completed
        assert list(done.recipe_invocation.selection_choices) == [key]
        assert [record.step.id for record in done.steps] == ["rank", "qualify", "trace", "price"]
        trace, price = done.steps[2:]
        assert trace.input_resolutions[0]["source"]["step_id"] == "qualify"
        assert trace.input_resolutions[0]["source_note"] == finish.reason
        assert trace.input_resolutions[0]["selection"]["reason"] == reason
        assert {tuple(item.values) for item in done.query_attempts[-1].spec.filters} == {("S99",), ("B",)}
        assert trace.result.primary.data[0]["product"] == "B"
        assert price.input_resolutions[0]["source"]["step_id"] == "trace"
        assert price.result.primary.data == trace.result.primary.data
        assert all(not step.uses and not step.params.get("targets") for step in done.recipe_snapshot.steps)
    finally:
        engine.jobs.shutdown()
