from types import SimpleNamespace

import pytest

from decision_layer.core.models import (
    AnalysisGoal, CallerInfo, Filter, GoalOutcome, MethodManifest, ParamSpec,
    PlanStep, Recipe, RecipeSelection, RoleSpec, RunConclusion,
)
from decision_layer.methods import InvalidBinding, registry
from decision_layer.methods.base import Method
from decision_layer.methods.context import Refused
from decision_layer.methods.output import Table
from decision_layer.recipes.authoring import RecipeEditError, validate_recipe
from decision_layer.recipes.loader import RecipeStore
from decision_layer.runs.engine import RunEngine
from decision_layer.runs.inventory_gate import InventoryGateError, inventory_decisions
from decision_layer.runs.store import MemoryRunStore
from tests.support.semantic import AMOUNT, CAT, CREDS, DT, Q3, FakeProvider


class Inventory(Method):
    manifest = MethodManifest(
        name="test.inventory", version="1.0.0", description="Check observed inventory",
        kind="query", execution="semantic_pushdown", outputs=["table"],
        roles={"metric": RoleSpec(kind="measure"), "product": RoleSpec(kind="dimension")},
    )

    def __init__(self, b_count):
        self.b_count = b_count

    async def run(self, ctx, bindings, params):
        if self.b_count == "refused":
            raise Refused("No inventory evidence was computed")
        data = await ctx.aggregate(
            measures={"value": bindings["metric"]}, dimensions={"product": bindings["product"]},
        )
        return Table([
            {**row, "warehouse": "W1", "unconfirmed": 0 if row["product"] == "A" else self.b_count}
            for row in data.records()
        ])


class Followup(Method):
    manifest = MethodManifest(
        name="test.inventory_followup", version="1.0.0", description="Read the target product",
        kind="query", execution="semantic_pushdown", outputs=["table"],
        roles={"metric": RoleSpec(kind="measure")},
        parameters={"filters": ParamSpec(type="filters", required=True)},
    )

    async def run(self, ctx, bindings, params):
        result = await ctx.aggregate(measures={"value": bindings["metric"]}, filters=params["filters"])
        return Table.from_dataset(result)


def setup(tmp_path, cube_meta, b_count):
    own = registry.copy()
    for method in (Inventory(b_count), Followup()):
        own.register(method)
    steps = [PlanStep(id="inventory", method="test.inventory", method_version="1.0.0",
                      bindings={"metric": AMOUNT, "product": CAT})]
    for product in ("B", "A"):  # A must still execute after an earlier blocked B step.
        steps.append(PlanStep(
            id=f"follow_{product.lower()}", goal_ids=[product.lower()],
            method="test.inventory_followup", method_version="1.0.0",
            bindings={"metric": AMOUNT},
            params={"filters": [Filter(member=CAT, operator="equals", values=[product]).model_dump()]},
        ))
    recipe = Recipe(name="inventory-review", version="1.0.0",
                    description="Check inventory for A and B", mode="pipeline",
                    semantic_scope={"primary_metric": AMOUNT}, steps=steps,
                    validators=[{"name": "inventory.coverage.v1", "params": {
                        "step_id": "inventory", "key_columns": ["product", "warehouse"],
                        "unknown_count_column": "unconfirmed",
                        "targets": {"a": ["A", "W1"], "b": ["B", "W1"]},
                    }}])
    store = RecipeStore(tmp_path, "cube", "local", registry=own)
    store.save(recipe, None)
    provider = FakeProvider(cube_meta)
    return SimpleNamespace(
        engine=RunEngine(provider, store, MemoryRunStore(), registry=own),
        recipe=recipe, provider=provider, caller=CallerInfo(subject="analyst"),
        goals=[AnalysisGoal(id=key, description=f"Review {key}", semantic_refs=[AMOUNT]) for key in ("a", "b")],
        selection=RecipeSelection(goal_ids=["a", "b"], reason="Review both pinned inventory targets."),
    )


def conclusion(status, evidence):
    return RunConclusion(
        answer="Review the observed stock evidence.",
        findings=[{"text": "Inventory coverage was inspected.", "step_indices": [0]}],
        goal_outcomes=[
            GoalOutcome(goal_id="a", status="supported", step_indices=[1]),
            GoalOutcome(goal_id="b", status=status, reason="The target requires more evidence.", step_indices=evidence),
        ],
    )


@pytest.mark.parametrize("b_count,disposition,code", [
    (1, "blocked", "INVENTORY_LOCATIONS_UNVERIFIED"),
    (None, "inconclusive", "INVENTORY_COUNT_UNKNOWN"),
    ("refused", "blocked", "INVENTORY_COVERAGE_NOT_COMPUTED"),
])
async def test_inventory_gate_is_scoped_and_refuses_direct_steps_before_queries(tmp_path, cube_meta, b_count, disposition, code):
    fixture = setup(tmp_path, cube_meta, b_count)
    engine = fixture.engine
    try:
        run = await engine.start(
            CREDS, fixture.caller, recipe="inventory-review@1.0.0",
            question="Review A and B", scope={"date_range": Q3, "time_dimension": DT},
            goals=fixture.goals, recipe_selection=fixture.selection, origin="mcp",
        )
        decisions = inventory_decisions(run)
        assert decisions["b"].code == code
        assert decisions["b"].details["disposition"] == disposition
        assert decisions["b"].details["scope"] == {"product": "B", "warehouse": "W1"}
        if b_count == "refused":
            assert [record.step.id for record in run.steps] == ["inventory"]
            assert decisions["a"].details["disposition"] == "blocked"
            assert not run.query_attempts
        else:
            assert decisions["a"].status == "pass"
            assert [record.step.id for record in run.steps] == ["inventory", "follow_a"]
            assert len(run.query_attempts) == 2
            assert run.query_attempts[1].spec.filters[0].values == ["A"]
        before = (fixture.provider.calls, run.query_attempts)
        with pytest.raises(InventoryGateError):
            await engine.step(
                CREDS, fixture.caller, run.id,
                fixture.recipe.steps[1].model_copy(update={"id": "b_manual", "goal_ids": ["a"]}),
            )
        if b_count != "refused":
            with pytest.raises(InvalidBinding):
                await engine.complete(fixture.caller, run.id, conclusion=conclusion("supported", [1]))
            with pytest.raises(InvalidBinding, match="only steps recorded for this goal"):
                await engine.complete(fixture.caller, run.id, conclusion=conclusion(disposition, [1]))
            completed = await engine.complete(fixture.caller, run.id, conclusion=conclusion(disposition, [0]))
            assert completed.status == "completed"
            with pytest.raises(InvalidBinding):
                await engine.revise_conclusion(fixture.caller, run.id, conclusion("supported", [1]), 0, "Try B as supported.")
            with pytest.raises(InvalidBinding, match="only steps recorded for this goal"):
                await engine.revise_conclusion(fixture.caller, run.id, conclusion(disposition, [1]), 0, "Try evidence from A.")
        assert (fixture.provider.calls, (await engine.store.get(run.id)).query_attempts) == before
    finally:
        engine.jobs.shutdown()


def test_inventory_recipe_rejects_unpinned_or_unscoped_steps(tmp_path, cube_meta):
    fixture = setup(tmp_path, cube_meta, 1)
    try:
        for update in ({"method_version": None}, {"goal_ids": []}):
            recipe = fixture.recipe.model_copy(deep=True)
            recipe.steps[1] = recipe.steps[1].model_copy(update=update)
            with pytest.raises(RecipeEditError):
                validate_recipe(recipe, registry=fixture.engine.registry)
    finally:
        fixture.engine.jobs.shutdown()
