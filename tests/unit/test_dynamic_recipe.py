"""Reusable selection rules change with evidence, never with remembered literals."""
import pytest

from decision_layer.core.models import CallerInfo, MethodParameterPolicy, ParamSpec, PlanStep, Recipe, Result, SelectionOutput
from decision_layer.core.errors import ProviderAccessDenied
from decision_layer.methods import registry
from decision_layer.methods import InvalidBinding
from decision_layer.recipes.authoring import RecipeEditError, validate_recipe
from decision_layer.recipes.from_run import RunPromotionError, candidate_from_run, runtime_recipe_from_run
from decision_layer.recipes.loader import RecipeStore
from decision_layer.runs.engine import RunEngine
from decision_layer.runs.expressions import AmbiguousSelection, UnresolvedExpression, resolve
from decision_layer.runs.store import MemoryRunStore
from tests.support.semantic import CAT, CREDS, DT, Q3, RR, SELLER, FakeProvider, ctx


@pytest.fixture
def provider(cube_meta):
    return FakeProvider(cube_meta)


def source(step_id, project="path"):
    return {"source": "step", "step_id": step_id, "output": "ranked_groups", "select": "first", "project": project}


def procedure():
    return Recipe(name="highest-group", version="1.0.0", description="Compare the leading group's rate",
                  semantic_scope={"primary_metric": RR}, mode="pipeline", steps=[
        PlanStep(id="groups", method="test.groups", bindings={"metric": RR, "dimensions": [CAT, SELLER]}, params={"top_n": 1}),
        PlanStep(id="members", method="test.groups", bindings={"metric": RR, "dimensions": [CAT, SELLER]}, params={"drill_path": source("groups")}),
        PlanStep(id="comparison", method="test.peers", bindings={"metric": RR},
                 params={"subject": source("members", "condition"), "peers": source("members", "parents")})])


async def execute(provider, tmp_path, recipe=None):
    store = RecipeStore(tmp_path, "cube", "local")
    recipe = recipe or procedure()
    if not store.list():
        store.save(recipe, None)
    engine = RunEngine(provider, store, MemoryRunStore())
    return await engine.start(CREDS, CallerInfo(subject="analyst"), recipe=recipe.name, question="Find the leading group",
                              scope={"date_range": list(Q3)})


async def test_same_recipe_reselects_department_and_member_and_preserves_global_population(provider, tmp_path):
    first = await execute(provider, tmp_path)
    assert first.status == "completed"
    assert first.steps[1].step.params["drill_path"] == [{"member": CAT, "value": "A"}]
    assert first.steps[2].step.params["subject"] == [{"member": SELLER, "value": "S1"}]
    assert first.steps[2].step.params["peers"] == [{"member": CAT, "value": "A"}]
    assert first.plan.scope["filters"] == []
    assert first.steps[1].requested_step.params["drill_path"] == source("groups")
    assert first.steps[2].input_resolutions[0]["resolved"] == [{"member": SELLER, "value": "S1"}]
    assert first.plan.steps[1].params["drill_path"] == source("groups")
    promoted = runtime_recipe_from_run(first)
    promoted.status = "published"
    counts = {}
    for row in provider.orders:
        if row[CAT] == "B" and Q3[0] <= row[DT] <= Q3[1]:
            key = row[SELLER]
            counts[key] = counts.get(key, 0) + 1
            row["returned"] = counts[key] <= (225 if key == "S6" else 175)
    second = await execute(provider, tmp_path)
    assert second.status == "completed"
    assert second.steps[1].step.params["drill_path"] == [{"member": CAT, "value": "B"}]
    assert second.steps[2].step.params["subject"] == [{"member": SELLER, "value": "S6"}]
    assert second.steps[2].step.params["peers"] == [{"member": CAT, "value": "B"}]
    assert second.steps[2].result.primary.data["rows"][1]["metric"] == 70
    assert second.steps[2].result.primary.data["rows"][2]["metric"] < 70
    assert first.steps[2].step.params["subject"][0]["value"] == "S1"
    replay = await execute(provider, tmp_path / "promoted", promoted)
    assert replay.status == "completed"
    assert replay.steps[1].step.params["drill_path"] == [{"member": CAT, "value": "B"}]
    assert replay.steps[2].step.params["subject"] == [{"member": SELLER, "value": "S6"}]
    assert replay.steps[2].requested_step.params["subject"] == source("members", "condition")
    assert first.steps[1].step.params["drill_path"] == [{"member": CAT, "value": "A"}]


async def test_editor_defaults_execute_through_the_canonical_engine(provider, tmp_path):
    from decision_layer.recipes.configuration import configure_step
    authored = procedure()
    authored.steps[1].params = {}
    authored.steps[2].params = {}
    for index in range(3):
        authored = configure_step(authored, index)
    run = await execute(provider, tmp_path, authored)
    assert run.status == "completed"
    assert run.steps[2].step.params["subject"] == [{"member": SELLER, "value": "S1"}]
    assert run.steps[2].step.params["peers"] == [{"member": CAT, "value": "A"}]
    assert run.steps[2].requested_step.params["subject"]["source"] == "step"


async def test_promotion_preserves_rules_and_dependency_closure(provider, tmp_path):
    run = await execute(provider, tmp_path)
    candidate = candidate_from_run(run, [0, 1, 2])
    assert candidate.recipe.steps[1].params["drill_path"] == source("groups")
    assert candidate.recipe.steps[2].params["subject"] == source("members", "condition")
    assert candidate.recipe.default_scope.date_range is None
    assert candidate.recipe.steps[0].purpose_context == "procedure"
    assert candidate.recipe.semantic_scope.required_filters == []
    with pytest.raises(RunPromotionError, match="Include the earlier steps"):
        candidate_from_run(run, [1, 2])
    # Old pipeline records can recover rules from their immutable snapshot.
    for record in run.steps:
        record.requested_step = None
    assert candidate_from_run(run, [0, 1, 2]).recipe.steps[1].params["drill_path"] == source("groups")


async def test_promotion_omits_original_intent_without_rewriting_the_run(provider, tmp_path):
    run = await execute(provider, tmp_path)
    run.recipe_snapshot = None
    run.plan.recipe = None
    run.steps[0].requested_step.purpose = "Compare sales in July through September"
    candidate = candidate_from_run(run, [0, 1, 2])
    assert not candidate.recipe.steps[0].purpose
    assert run.steps[0].requested_step.purpose == "Compare sales in July through September"
    assert candidate.recipe.steps[0].purpose_context == "source_run"
    assert candidate.recipe.default_scope.date_range is None
    run.steps[0].requested_step.purpose_context = "procedure"
    assert candidate_from_run(run, [0, 1, 2]).recipe.steps[0].purpose_context == "procedure"


async def test_default_registration_builds_runtime_rules_without_copying_winner_values(provider, tmp_path):
    run = await execute(provider, tmp_path)
    run.recipe_snapshot = None
    for record in run.steps:
        record.requested_step = record.step.model_copy(deep=True)
    original = run.model_dump()
    recipe = runtime_recipe_from_run(run)
    assert recipe.steps[1].params["drill_path"] == source("groups")
    assert recipe.steps[2].params["subject"] == source("members", "condition")
    assert recipe.steps[2].params["peers"] == source("members", "parents")
    assert recipe.semantic_scope.required_filters == []
    assert run.model_dump() == original
    recipe.status = "published"
    replay = await execute(provider, tmp_path / "promoted", recipe)
    assert replay.steps[2].step.params["subject"] == [{"member": SELLER, "value": "S1"}]



async def test_unconnected_target_becomes_required_runtime_input_without_literal_default(provider, tmp_path):
    run = await execute(provider, tmp_path)
    run.recipe_snapshot = None
    run.steps = [run.steps[2]]
    run.steps[0].requested_step = run.steps[0].step.model_copy(deep=True)
    recipe = runtime_recipe_from_run(run)
    assert recipe.steps[0].params["subject"] == {"source": "input", "name": "comparison_subject"}
    assert recipe.inputs["comparison_subject"].required
    assert recipe.inputs["comparison_subject"].default is None
    assert recipe.inputs["comparison_peers"].default is None


async def test_default_registration_preserves_explicit_fixed_method_policy(provider, tmp_path):
    recipe = procedure()
    fixed = {"subject": [{"member": SELLER, "value": "S1"}], "peers": [{"member": CAT, "value": "A"}]}
    recipe.method_parameters = {"test.peers": MethodParameterPolicy(fixed=fixed)}
    recipe.steps[2].params = fixed
    run = await execute(provider, tmp_path, recipe)
    promoted = runtime_recipe_from_run(run)
    assert promoted.steps[2].params["subject"] == fixed["subject"]
    assert promoted.steps[2].params["peers"] == fixed["peers"]


async def test_display_limit_does_not_limit_eligible_selection_and_terminal_groups_export(provider):
    result = await registry.run("test.groups", ctx(provider), {"metric": RR, "dimensions": [CAT]}, {"top_n": 1})
    output = result.selections["ranked_groups"]
    assert output.complete and len(output.candidates) == 2
    assert len(result.primary.data["rows"]) == 1
    assert result.primary.data["next_candidates"] == []
    assert resolve(source("first", "condition"), None, {"first": result}) == [{"member": CAT, "value": "A"}]


def result(scores, complete=True):
    return Result(status="success", selections={"ranked_groups": SelectionOutput(complete=complete, rank_by="metric", direction="desc",
        candidates=[{"path": [{"member": CAT, "value": str(i)}], "score": score} for i, score in enumerate(scores)])})


@pytest.mark.parametrize("earlier", [result([], True), result([10], False), Result(status="refused"), Result(status="failed")])
def test_unavailable_selection_never_falls_back_to_previous_values(earlier):
    with pytest.raises(UnresolvedExpression):
        resolve(source("groups"), None, {"groups": earlier})


def test_full_precision_ties_and_projection_validation():
    with pytest.raises(AmbiguousSelection):
        resolve(source("groups"), None, {"groups": result([10, 10])})
    assert resolve(source("groups"), None, {"groups": result([1.0000002, 1.0000001])})[0]["value"] == "0"
    with pytest.raises(UnresolvedExpression):
        resolve({**source("groups"), "project": "sql"}, None, {"groups": result([10])})


def shared_selection_recipe():
    named = {"source": "selection", "name": "meeting_candidates"}
    return Recipe(
        name="shared-selection", version="1.0.0", description="Investigate the same candidate in two steps",
        semantic_scope={"primary_metric": RR}, mode="pipeline",
        selections={"meeting_candidates": source("groups", "filters")},
        steps=[
            PlanStep(id="groups", method="test.groups", bindings={"metric": RR, "dimensions": [CAT]}),
            PlanStep(id="compare", method="test.filtered_rank", bindings={"value": RR, "group": CAT},
                     params={"selected_filters": named}),
            PlanStep(id="check", method="test.filtered_rank", bindings={"value": RR, "group": CAT},
                     params={"selected_filters": [named, {"member": SELLER, "operator": "notEquals", "values": ["S99"]}]}),
        ],
    )


@pytest.fixture
def selection_registry():
    from decision_layer.methods import DataInput, python_method
    from examples.methods.authoring.plain_python import rank_groups

    own = registry.copy()
    own.register(python_method(rank_groups, name="test.filtered_rank", version="1.0.0", inputs={
        "data": DataInput(measures=["value"], dimensions=["group"], filters_parameter="selected_filters"),
    }))
    return own


async def test_shared_selection_round_trips_and_records_both_query_inputs(provider, tmp_path, selection_registry):
    recipe = shared_selection_recipe()
    store = RecipeStore(tmp_path, "cube", "local", registry=selection_registry)
    store.save(recipe, None)
    saved = store.get(recipe.name)
    assert saved.selections == recipe.selections
    assert saved.steps[1].params == recipe.steps[1].params
    assert saved.steps[2].params == recipe.steps[2].params
    assert [step.uses for step in saved.steps] == [[], ["groups"], ["groups"]]
    engine = RunEngine(provider, store, MemoryRunStore(), registry=selection_registry)
    try:
        run = await engine.start(CREDS, CallerInfo(subject="analyst"), recipe=recipe.name,
                                 question="Investigate the leading group twice", scope={"date_range": list(Q3)})
        assert run.status == "completed"
        expected = {"member": CAT, "operator": "equals", "values": ["A"]}
        for consumer in run.steps[1:]:
            assert consumer.step.params["selected_filters"][0] == expected
            resolution = consumer.input_resolutions[0]
            assert resolution["source"] == {"source": "selection", "name": "meeting_candidates"}
            assert resolution["selection"]["step_id"] == "groups"
            assert resolution["selection"]["output"] == "ranked_groups"
        assert provider.calls == 3
        assert candidate_from_run(run, [0, 1, 2], registry=selection_registry).recipe.selections == recipe.selections
    finally:
        engine.jobs.shutdown()


async def test_shared_selection_uses_current_invocations_producer(provider, tmp_path, selection_registry):
    from decision_layer.core.models import AnalysisGoal, RecipeSelection

    recipe = shared_selection_recipe()
    store = RecipeStore(tmp_path, "cube", "local", registry=selection_registry)
    store.save(recipe, None)
    engine = RunEngine(provider, store, MemoryRunStore(), registry=selection_registry)
    caller = CallerInfo(subject="analyst")
    try:
        run = await engine.start(CREDS, caller, recipe=None, question="Explore then use the procedure",
                                 goals=[AnalysisGoal(id="compare", description="Compare groups", semantic_refs=[RR])],
                                 scope={"date_range": list(Q3)})
        await engine.step(CREDS, caller, run.id, recipe.steps[0])
        run = await engine.use_recipe(CREDS, caller, run.id, recipe.name,
                                      RecipeSelection(reason="Reuse the comparison", goal_ids=["compare"]), {})
        assert run.recipe_invocation.completed
        assert [record.step.id for record in run.steps] == ["groups", "recipe_1_groups", "recipe_1_compare", "recipe_1_check"]
        assert run.recipe_snapshot.selections["meeting_candidates"].step_id == "groups"
        assert all(record.input_resolutions[0]["selection"]["step_id"] == "recipe_1_groups" for record in run.steps[2:])
        promoted = candidate_from_run(run, [1, 2, 3], registry=selection_registry).recipe
        assert promoted.selections["meeting_candidates"].step_id == "recipe_1_groups"
    finally:
        engine.jobs.shutdown()


def test_shared_selection_rejects_unknown_forward_and_non_filter_references(selection_registry):
    recipe = shared_selection_recipe()
    validate_recipe(recipe, registry=selection_registry)

    orphan = recipe.model_copy(update={"selections": {}})
    with pytest.raises(RecipeEditError, match="declared in the Recipe"):
        validate_recipe(orphan, registry=selection_registry)

    later = recipe.model_copy(update={"steps": [recipe.steps[1], recipe.steps[0], recipe.steps[2]]})
    with pytest.raises(RecipeEditError, match="earlier step"):
        validate_recipe(later, registry=selection_registry)

    wrong_type = recipe.model_copy(deep=True)
    wrong_type.steps[1].params = {"descending": recipe.steps[1].params["selected_filters"]}
    with pytest.raises(RecipeEditError, match="condition list"):
        validate_recipe(wrong_type, registry=selection_registry)


def test_shared_selection_never_widens_to_unfiltered_when_candidate_is_unavailable():
    recipe = shared_selection_recipe()
    named = recipe.steps[1].params["selected_filters"]
    for earlier in (result([]), result([10], complete=False)):
        with pytest.raises(UnresolvedExpression, match="no complete eligible selection"):
            resolve(named, recipe, {"groups": earlier})
    with pytest.raises(AmbiguousSelection):
        resolve(named, recipe, {"groups": result([10, 10])})


def agent_selection_recipe():
    from decision_layer.core.models import StepSelectionSource

    recipe = shared_selection_recipe()
    recipe.steps[0].purpose = "Investigate a group other than the largest group."
    recipe.selections["meeting_candidates"] = StepSelectionSource(
        source="step", step_id="groups", output="ranked_groups", select="agent", project="filters",
        label="Group to investigate",
    )
    return recipe


def linked_rank_recipe(registry):
    from decision_layer.methods import DataInput, python_method
    from examples.methods.authoring.plain_python import rank_groups

    required = python_method(rank_groups, name="test.required_filtered_rank", version="1.0.0", inputs={
        "data": DataInput(measures=["value"], dimensions=["group"], filters_parameter="selected_filters"),
    })
    required.manifest.parameters["selected_filters"] = ParamSpec(type="filters", required=True)
    registry.register(required)
    recipe = shared_selection_recipe()
    recipe.selections = {}
    recipe.steps[1].method = "test.required_filtered_rank"
    for step in recipe.steps[1:]:
        step.uses = ["groups"]
        step.params = {}
    return recipe


def natural_rank_recipe(registry):
    recipe = linked_rank_recipe(registry)
    for step in recipe.steps:
        step.uses = []
    recipe.steps[0].purpose = "Rank categories for the meeting."
    recipe.steps[1].purpose = "Compare the chosen categories."
    recipe.steps[2].purpose = "Inspect the same chosen @ecom_product.category_nm categories."
    recipe.steps.append(recipe.steps[2].model_copy(update={"id": "inventory", "purpose": "Review inventory coverage."}))
    return recipe


async def test_purpose_only_handoff_uses_one_choice_and_keeps_independent_inventory_unfiltered(provider, tmp_path, selection_registry):
    from decision_layer.core.models import AgentSelectionChoice

    recipe = natural_rank_recipe(selection_registry)
    store = RecipeStore(tmp_path, "cube", "local", registry=selection_registry)
    store.save(recipe, None)
    initial_yaml = next(tmp_path.glob("*.yaml")).read_text()
    assert "selections:" not in initial_yaml and "uses:" not in initial_yaml
    engine = RunEngine(provider, store, MemoryRunStore(), registry=selection_registry)
    caller = CallerInfo(subject="analyst")
    period = {"date_range": list(Q3), "filters": [{"member": SELLER, "operator": "notEquals", "values": ["S99"]}]}
    try:
        run = await engine.start(CREDS, caller, recipe=recipe.name, question="Prepare meeting", scope=period)
        request = run.awaiting_wiring
        assert request["step_id"] == "compare" and request["uses"][0]["step_id"] == "groups"
        choice_name, details = next(iter(request["selections"].items()))
        assert details["step_id"] == "groups" and details["output"] == "ranked_groups"
        choice = AgentSelectionChoice(ranks=[2], reason="Investigate the second eligible category")
        run, _ = await engine.step(CREDS, caller, run.id, PlanStep(id="compare", method="test.required_filtered_rank"),
                                   selection_choices={choice_name: choice})
        assert run.status == "completed" and not run.awaiting_wiring
        assert len(run.recipe_invocation.selection_choices) == 1
        assert not run.recipe_snapshot.selections and all(not step.uses for step in run.recipe_snapshot.steps)
        for record in run.steps[1:3]:
            recorded = record.input_resolutions[0]["selection"]
            assert (recorded["step_id"], recorded["ranks"], recorded["reason"]) == ("groups", [2], choice.reason)
            assert record.step.params["selected_filters"][0]["values"] == ["B"]
        assert run.steps[3].step.bindings["group"] == CAT
        assert run.steps[3].step.params["selected_filters"] == [] and not run.steps[3].input_resolutions
        for attempt in run.query_attempts[1:3]:
            assert {(item.member, item.operator, tuple(item.values)) for item in attempt.spec.filters} == {
                (SELLER, "notEquals", ("S99",)), (CAT, "equals", ("B",)),
            }
        assert [item.member for item in run.query_attempts[3].spec.filters] == [SELLER]

        promoted = candidate_from_run(run, [0, 1, 2, 3], registry=selection_registry).recipe
        assert not promoted.selections and all(not step.uses for step in promoted.steps)
        assert all("selected_filters" not in step.params for step in promoted.steps[1:3])
        assert [step.purpose for step in promoted.steps] == [step.purpose for step in recipe.steps]
        store.save(promoted, None)
        promoted_yaml = next(tmp_path.glob(f"{promoted.name}*.yaml")).read_text()
        assert "selections:" not in promoted_yaml and "uses:" not in promoted_yaml and choice_name not in promoted_yaml
        with pytest.raises(RunPromotionError, match="Include the earlier steps"):
            candidate_from_run(run, [1, 2, 3], registry=selection_registry)
    finally:
        engine.jobs.shutdown()


async def test_linked_rank_without_recipe_selection_asks_once_and_keeps_scope(provider, tmp_path, selection_registry):
    from decision_layer.core.models import AgentSelectionChoice

    recipe = linked_rank_recipe(selection_registry)
    store = RecipeStore(tmp_path, "cube", "local", registry=selection_registry)
    store.save(recipe, None)
    assert "selections:" not in next(tmp_path.glob("*.yaml")).read_text()
    engine = RunEngine(provider, store, MemoryRunStore(), registry=selection_registry)
    caller = CallerInfo(subject="analyst")
    period = {"date_range": list(Q3), "filters": [{"member": SELLER, "operator": "notEquals", "values": ["S99"]}]}
    try:
        run = await engine.start(CREDS, caller, recipe=recipe.name, question="Prepare meeting", scope=period)
        request = run.awaiting_wiring
        assert request["step_id"] == "compare" and not request["open_inputs"]
        selection, details = next(iter(request["selections"].items()))
        assert details["step_id"] == "groups" and details["output"] == "ranked_groups"
        assert not run.recipe_snapshot.selections and not run.recipe_snapshot.steps[1].params
        choice = AgentSelectionChoice(ranks=[2], reason="Investigate the second eligible group")
        run, _ = await engine.step(CREDS, caller, run.id, PlanStep(id="compare", method="test.required_filtered_rank"),
                                   selection_choices={selection: choice})
        assert run.status == "completed" and not run.awaiting_wiring
        assert len(run.recipe_invocation.selection_choices) == 1 and not run.recipe_snapshot.selections
        assert [record.input_resolutions[0]["selection"]["ranks"] for record in run.steps[1:]] == [[2], [2]]
        assert [record.step.params["selected_filters"][0]["values"] for record in run.steps[1:]] == [["B"], ["B"]]
        for attempt in run.query_attempts[1:]:
            assert {(item.member, item.operator, tuple(item.values)) for item in attempt.spec.filters} == {
                (SELLER, "notEquals", ("S99",)), (CAT, "equals", ("B",)),
            }
        promoted = candidate_from_run(run, [0, 1, 2], registry=selection_registry).recipe
        assert not promoted.selections and all("selected_filters" not in step.params for step in promoted.steps[1:])
        assert [step.uses for step in promoted.steps[1:]] == [["groups"], ["groups"]]
        with pytest.raises(RunPromotionError, match="Include the earlier steps"):
            candidate_from_run(run, [1, 2], registry=selection_registry)
    finally:
        engine.jobs.shutdown()


@pytest.mark.parametrize("ambiguous", [False, True])
@pytest.mark.parametrize("purpose_only", [False, True])
async def test_linked_rank_refuses_incomplete_or_ambiguous_route(provider, tmp_path, selection_registry, monkeypatch, ambiguous, purpose_only):
    recipe = natural_rank_recipe(selection_registry) if purpose_only else linked_rank_recipe(selection_registry)
    if ambiguous:
        if not purpose_only:
            recipe.steps[1].uses.append("another_ranking")
        recipe.steps.insert(1, recipe.steps[0].model_copy(update={"id": "another_ranking"}))
    else:
        monkeypatch.setattr("tests.support.query_methods.MAX_GROUPS", 2)
    store = RecipeStore(tmp_path, "cube", "local", registry=selection_registry)
    store.save(recipe, None)
    engine = RunEngine(provider, store, MemoryRunStore(), registry=selection_registry)
    try:
        run = await engine.start(CREDS, CallerInfo(subject="analyst"), recipe=recipe.name,
                                 question="Prepare meeting", scope={"date_range": list(Q3)})
        assert run.status == "failed" and run.awaiting_wiring is None
        assert provider.calls == (2 if ambiguous else 1)
        assert ("Multiple ranked" if ambiguous else "no complete eligible selection") in run.steps[-1].result.warnings[0]
    finally:
        engine.jobs.shutdown()


@pytest.mark.parametrize("purpose_only", [False, True])
async def test_linked_rank_reads_the_current_invocations_producer(provider, tmp_path, selection_registry, purpose_only):
    from decision_layer.core.models import AgentSelectionChoice, AnalysisGoal, RecipeSelection

    recipe = natural_rank_recipe(selection_registry) if purpose_only else linked_rank_recipe(selection_registry)
    store = RecipeStore(tmp_path, "cube", "local", registry=selection_registry)
    store.save(recipe, None)
    engine = RunEngine(provider, store, MemoryRunStore(), registry=selection_registry)
    caller = CallerInfo(subject="analyst")
    try:
        run = await engine.start(CREDS, caller, recipe=None, question="Explore then reuse",
                                 goals=[AnalysisGoal(id="compare", description="Compare groups", semantic_refs=[RR])],
                                 scope={"date_range": list(Q3)})
        await engine.step(CREDS, caller, run.id, recipe.steps[0])
        run = await engine.use_recipe(CREDS, caller, run.id, recipe.name,
                                      RecipeSelection(reason="Use the saved procedure", goal_ids=["compare"]), {})
        name, preview = next(iter(run.awaiting_wiring["selections"].items()))
        assert preview["step_id"] == "recipe_1_groups"
        done, _ = await engine.step(CREDS, caller, run.id,
                                    PlanStep(id="recipe_1_compare", method="test.required_filtered_rank"),
                                    selection_choices={name: AgentSelectionChoice(ranks=[1], reason="Inspect the leader")})
        assert done.recipe_invocation.completed
        assert done.recipe_invocation.selection_choices[name].step_id == "recipe_1_groups"
        assert all(record.input_resolutions[0]["selection"]["step_id"] == "recipe_1_groups" for record in done.steps[2:4])
    finally:
        engine.jobs.shutdown()


async def test_optional_only_or_explicit_filter_links_do_not_start_a_choice(provider, tmp_path, selection_registry):
    recipe = linked_rank_recipe(selection_registry)
    recipe.steps[1].params = {"selected_filters": []}
    store = RecipeStore(tmp_path, "cube", "local", registry=selection_registry)
    store.save(recipe, None)
    engine = RunEngine(provider, store, MemoryRunStore(), registry=selection_registry)
    try:
        run = await engine.start(CREDS, CallerInfo(subject="analyst"), recipe=recipe.name,
                                 question="Inspect context", scope={"date_range": list(Q3)})
        assert run.status == "completed" and run.awaiting_wiring is None
        assert not run.recipe_invocation.selection_choices
        assert all(not record.input_resolutions for record in run.steps[1:])
        assert provider.calls == 3
    finally:
        engine.jobs.shutdown()


@pytest.mark.parametrize("purpose_only", [False, True])
async def test_link_only_preview_pauses_and_resumes_with_no_stored_recipe_selection(provider, tmp_path, selection_registry, purpose_only):
    from decision_layer.core.models import AgentSelectionChoice

    recipe = natural_rank_recipe(selection_registry) if purpose_only else linked_rank_recipe(selection_registry)
    engine = RunEngine(provider, RecipeStore(tmp_path, "cube", "local", registry=selection_registry),
                       MemoryRunStore(), registry=selection_registry)
    caller = CallerInfo(subject="analyst")
    try:
        run = await engine.preview(CREDS, caller, recipe, 1, {"date_range": list(Q3)}, origin="mcp")
        assert run.awaiting_wiring and run.recipe_invocation
        alias = next(iter(run.awaiting_wiring["selections"]))
        done, _ = await engine.step(CREDS, caller, run.id, PlanStep(id="compare", method="test.required_filtered_rank"),
                                    selection_choices={alias: AgentSelectionChoice(ranks=[1], reason="Check the leader")})
        assert done.status == "completed" and not done.awaiting_wiring
        assert [record.step.id for record in done.steps] == ["groups", "compare"]
        assert not done.recipe_snapshot.selections
    finally:
        engine.jobs.shutdown()


async def test_agent_selects_once_and_later_steps_reuse_the_recorded_candidates(provider, tmp_path, selection_registry):
    from decision_layer.core.models import AgentSelectionChoice

    recipe = agent_selection_recipe()
    store = RecipeStore(tmp_path, "cube", "local", registry=selection_registry)
    store.save(recipe, None)
    saved = store.get(recipe.name)
    assert "count" not in saved.selections["meeting_candidates"].model_dump(exclude_none=True)
    engine = RunEngine(provider, store, MemoryRunStore(), registry=selection_registry)
    caller = CallerInfo(subject="analyst")
    try:
        run = await engine.start(CREDS, caller, recipe=recipe.name, question="Review an eligible group",
                                 scope={"date_range": list(Q3)})
        assert provider.calls == 1
        assert [record.step.id for record in run.steps] == ["groups"]
        assert run.awaiting_wiring["step_id"] == "compare"
        prompt = run.awaiting_wiring["selections"]["meeting_candidates"]
        assert prompt["purpose"] == recipe.steps[0].purpose
        assert [(item["rank"], item["path"][0]["value"]) for item in prompt["candidates"]] == [(1, "A"), (2, "B")]

        step = PlanStep(id="compare", method="test.filtered_rank")
        with pytest.raises(InvalidBinding, match="shared selections requested"):
            await engine.step(CREDS, caller, run.id, step)
        with pytest.raises(UnresolvedExpression, match="verified ranking"):
            await engine.step(CREDS, caller, run.id, step, selection_choices={
                "meeting_candidates": AgentSelectionChoice(ranks=[3], reason="Not a returned candidate"),
            })
        pending = await engine.store.get(run.id)
        assert not pending.recipe_invocation.selection_choices
        assert pending.awaiting_wiring["step_id"] == "compare"
        assert provider.calls == 1

        choice = AgentSelectionChoice(ranks=[2], reason="Investigate the eligible alternative")
        run, _ = await engine.step(CREDS, caller, run.id, step, selection_choices={"meeting_candidates": choice})
        selected = run.recipe_invocation.selection_choices["meeting_candidates"]
        assert run.status == "completed" and run.awaiting_wiring is None
        assert selected.candidates[0].path[0].value == "B"
        assert selected.ranks == [2] and selected.reason == choice.reason
        assert [record.step.params["selected_filters"][0]["values"] for record in run.steps[1:]] == [["B"], ["B"]]
        assert [record.input_resolutions[0]["selection"]["ranks"] for record in run.steps[1:]] == [[2], [2]]
        with pytest.raises(InvalidBinding, match="not waiting"):
            await engine.step(CREDS, caller, run.id, step, selection_choices={"meeting_candidates": choice})

        again = await engine.start(CREDS, caller, recipe=recipe.name, question="Review another week",
                                   scope={"date_range": list(Q3)})
        assert again.awaiting_wiring["step_id"] == "compare"
        assert again.recipe_invocation.selection_choices == {}
    finally:
        engine.jobs.shutdown()


async def test_preview_can_resume_at_agent_selection_without_running_later_steps(provider, tmp_path, selection_registry):
    from decision_layer.core.models import AgentSelectionChoice

    recipe = agent_selection_recipe()
    engine = RunEngine(provider, RecipeStore(tmp_path, "cube", "local", registry=selection_registry),
                       MemoryRunStore(), registry=selection_registry)
    caller = CallerInfo(subject="analyst")
    try:
        run = await engine.preview(CREDS, caller, recipe, 1, {"date_range": list(Q3)}, origin="mcp")
        assert run.recipe_invocation is not None and run.awaiting_wiring["step_id"] == "compare"
        done, _ = await engine.step(CREDS, caller, run.id, PlanStep(id="compare", method="test.filtered_rank"),
                                    selection_choices={"meeting_candidates": AgentSelectionChoice(ranks=[2], reason="Try the second group")})
        assert done.status == "completed" and done.awaiting_wiring is None
        assert [record.step.id for record in done.steps] == ["groups", "compare"]
        assert provider.calls == 2
    finally:
        engine.jobs.shutdown()


async def test_incomplete_agent_ranking_blocks_before_any_consumer_query(provider, tmp_path, selection_registry, monkeypatch):
    recipe = agent_selection_recipe()
    monkeypatch.setattr("tests.support.query_methods.MAX_GROUPS", 2)
    store = RecipeStore(tmp_path, "cube", "local", registry=selection_registry)
    store.save(recipe, None)
    engine = RunEngine(provider, store, MemoryRunStore(), registry=selection_registry)
    try:
        run = await engine.start(CREDS, CallerInfo(subject="analyst"), recipe=recipe.name,
                                 question="Review an eligible group", scope={"date_range": list(Q3)})
        assert run.status == "failed" and not run.awaiting_wiring
        assert "no complete eligible selection" in run.steps[-1].result.warnings[0]
        assert provider.calls == 1
    finally:
        engine.jobs.shutdown()


async def test_truncated_provider_population_refuses_selection(provider, tmp_path, monkeypatch):
    monkeypatch.setattr("tests.support.query_methods.MAX_GROUPS", 2)
    run = await execute(provider, tmp_path)
    assert run.status == "failed" and len(run.steps) == 2
    assert not run.steps[0].result.selections["ranked_groups"].complete
    assert run.steps[1].result.provenance.queries == []


async def test_tie_requires_input_without_executing_next_query(provider, tmp_path):
    for row in provider.orders:
        if row[CAT] == "B" and Q3[0] <= row[DT] <= Q3[1]:
            row["returned"] = True
    run = await execute(provider, tmp_path)
    assert run.status == "open" and len(run.steps) == 3
    assert run.steps[2].result.status == "needs_input"
    assert len(run.steps[2].result.needs_input["candidates"]) == 2
    assert run.steps[2].result.provenance.queries == []


async def test_explicit_fixed_group_stays_fixed_and_is_flagged_for_review(provider, tmp_path):
    recipe = procedure()
    recipe.steps[2].params = {"subject": [{"member": SELLER, "value": "S1"}], "peers": []}
    run = await execute(provider, tmp_path, recipe)
    assert run.steps[2].step.params["subject"] == [{"member": SELLER, "value": "S1"}]
    assert any("fixed group" in note for note in candidate_from_run(run, [0, 1, 2]).review_notes)


async def test_declared_runtime_inputs_are_typed_and_preserved(provider, tmp_path):
    recipe = procedure()
    recipe.inputs = {"subject": ParamSpec(type="drill_path", required=True)}
    recipe.steps[2].params["subject"] = {"source": "input", "name": "subject"}
    validate_recipe(recipe)
    recipes = RecipeStore(tmp_path, "cube", "local")
    recipes.save(recipe, None)
    engine = RunEngine(provider, recipes, MemoryRunStore())
    with pytest.raises(InvalidBinding):
        await engine.start(CREDS, CallerInfo(subject="a"), recipe=recipe.name, question="Test", scope={})
    with pytest.raises(InvalidBinding):
        await engine.start(CREDS, CallerInfo(subject="a"), recipe=recipe.name, question="Test", scope={"inputs": {"subject": "S1"}})
    run = await engine.start(CREDS, CallerInfo(subject="a"), recipe=recipe.name, question="Test",
                             scope={"date_range": list(Q3), "inputs": {"subject": [{"member": SELLER, "value": "S1"}]}})
    assert run.status == "completed"
    assert run.steps[2].input_resolutions[0]["source"]["source"] == "input"
    assert candidate_from_run(run, [0, 1, 2]).recipe.inputs == recipe.inputs


@pytest.mark.parametrize("change", ["forward", "output", "type", "fixed"])
def test_invalid_source_contracts_are_rejected_before_saving(change):
    recipe = procedure()
    if change == "forward":
        recipe.steps[1].params["drill_path"] = source("comparison")
    elif change == "output":
        recipe.steps[1].params["drill_path"]["output"] = "arbitrary_json"
    elif change == "type":
        recipe.steps[1].params["top_n"] = source("groups")
    else:
        recipe.method_parameters = {"test.groups": MethodParameterPolicy(fixed={"drill_path": source("groups")})}
    with pytest.raises(RecipeEditError):
        validate_recipe(recipe)


async def test_current_credentials_revalidated_before_downstream_execution(provider, tmp_path):
    engine = RunEngine(provider, RecipeStore(tmp_path, "cube", "local"), MemoryRunStore())
    caller = CallerInfo(subject="analyst")
    run = await engine.start(CREDS, caller, recipe=None, question="Investigate", scope={"date_range": list(Q3)})
    await engine.step(CREDS, caller, run.id, procedure().steps[0])
    calls = provider.calls
    from decision_layer.semantic.credentials import RequestCredentials
    with pytest.raises(ProviderAccessDenied):
        await engine.step(RequestCredentials("bad"), caller, run.id, procedure().steps[1])
    assert provider.calls == calls


pytestmark = pytest.mark.usefixtures("query_methods")
