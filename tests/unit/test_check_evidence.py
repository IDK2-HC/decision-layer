from datetime import datetime, timezone

import pytest

from decision_layer.api.app import create_app
from decision_layer.core.ids import method_ref
from decision_layer.core.models import (
    AnalysisGoal,
    AnalysisPlan,
    Artifact,
    CallerInfo,
    DatasetSpec,
    GoalOutcome,
    PlanStep,
    Provenance,
    QueryAttempt,
    Recipe,
    RecipeInvocation,
    Result,
    Run,
    RunConclusion,
    RunFinding,
    RunningJob,
    StepRecord,
    TimeScope,
    ValidationResult,
)
from decision_layer.mcp import server
from decision_layer.methods import InvalidBinding
from decision_layer.runs.check_evidence import run_response
from decision_layer.runs.goals import validate_outcomes
from decision_layer.runs.inventory_gate import (
    INVENTORY_VALIDATOR,
    inventory_check,
    inventory_results,
)
from decision_layer.runs.store import MemoryRunStore
from decision_layer.settings import Settings
from tests.support.agent import AgentTestClient
from tests.support.semantic import AMOUNT, DT, Q3, FakeProvider


A = "scope_a"
B = "scope_b"
RUN_ID = "run_fixture"


def fixture_run() -> Run:
    steps = [
        PlanStep(
            id="coverage",
            method="test.coverage",
            method_version="1.0.0",
            goal_ids=[A, B],
        ),
        PlanStep(
            id="follow_up_a",
            method="test.details",
            method_version="1.0.0",
            goal_ids=[A],
        ),
        PlanStep(
            id="follow_up_b",
            method="test.details",
            method_version="1.0.0",
            goal_ids=[B],
        ),
    ]
    recipe = Recipe(
        name="fixture-review",
        version="1.0.0",
        description="Check inventory coverage",
        mode="pipeline",
        steps=steps,
        validators=[
            {
                "name": INVENTORY_VALIDATOR,
                "params": {
                    "step_id": "coverage",
                    "key_columns": ["product", "warehouse"],
                    "unknown_count_column": "unknown",
                    "targets": {A: ["A", "W1"], B: ["B", "W1"]},
                },
            }
        ],
    )
    invocation = RecipeInvocation(
        recipe="recipe://fixture-review@1.0.0",
        goal_ids=[A, B],
        step_id_map={step.id: f"r1_{step.id}" for step in steps},
    )
    coverage = Result(
        status="success",
        primary=Artifact(
            type="table",
            data=[
                {"product": "A", "warehouse": "W1", "unknown": 0},
                {"product": "B", "warehouse": "W1", "unknown": 1},
            ],
        ),
        provides=["comparison"],
        provenance=Provenance(semantic_refs=[AMOUNT]),
    )
    coverage.validation = inventory_results(inventory_check(recipe), coverage)
    followup = Result(
        status="success",
        primary=Artifact(type="table", data=[{"product": "A", "value": 10}]),
        provides=["comparison"],
        provenance=Provenance(semantic_refs=[AMOUNT]),
    )
    attempt = QueryAttempt(
        spec=DatasetSpec(
            grain="aggregate",
            measures=[AMOUNT],
            time=TimeScope(dimension=DT, date_range=Q3),
        ),
        status="success",
        step_id=invocation.step_id_map["coverage"],
    )
    return Run(
        id=RUN_ID,
        origin="mcp",
        caller=CallerInfo(subject="local"),
        plan=AnalysisPlan(
            question="Verify both product scopes.", scope={"date_range": Q3}
        ),
        recipe_snapshot=recipe,
        recipe_invocation=invocation,
        goals=[
            AnalysisGoal(
                id=goal_id,
                description=goal_id,
                semantic_refs=[AMOUNT],
                required_capabilities=["comparison"],
            )
            for goal_id in (A, B)
        ],
        steps=[
            record(invocation, steps[0], coverage),
            record(invocation, steps[1], followup),
        ],
        validation=[
            ValidationResult(
                validator="period", status="pass", code="SKIPPED", message="Skipped"
            )
        ],
        query_attempts=[attempt],
    )


def record(invocation: RecipeInvocation, step: PlanStep, result: Result) -> StepRecord:
    now = datetime.now(timezone.utc)
    return StepRecord(
        method=method_ref(step.method, step.method_version),
        invocation_id=invocation.id,
        step=step.model_copy(update={"id": invocation.step_id_map[step.id]}),
        result=result,
        started_at=now,
        finished_at=now,
    )


def conclusion() -> RunConclusion:
    return RunConclusion(
        answer="Supported for A. Hold B for inventory verification.",
        findings=[RunFinding(text="Reviewed A.", step_indices=[1])],
        goal_outcomes=[
            GoalOutcome(goal_id=A, status="supported", step_indices=[1]),
            GoalOutcome(
                goal_id=B,
                status="blocked",
                reason="Unverified locations",
                reason_code="data_insufficient",
            ),
        ],
    )


@pytest.mark.parametrize("missing", [False, True])
def test_supported_goal_requires_completed_followups_and_a_citation(missing):
    run = fixture_run()
    claimed = conclusion()
    if missing:
        run.steps.pop()
    claimed.goal_outcomes[0].step_indices = [0]
    with pytest.raises(InvalidBinding) as rejected:
        validate_outcomes(run, claimed)
    assert rejected.value.details["check_code"] == "INVENTORY_FOLLOWUP_NOT_VERIFIED"


def test_missing_inventory_gate_and_cross_goal_evidence_cannot_support_a_goal():
    run = fixture_run()
    claimed = conclusion()
    run.steps[1].step.goal_ids = [B]
    with pytest.raises(InvalidBinding, match="only steps recorded for this goal"):
        validate_outcomes(run, claimed)
    run.steps[0].result.validation = []
    with pytest.raises(InvalidBinding) as rejected:
        validate_outcomes(run, claimed)
    assert rejected.value.details["check_code"] == "INVENTORY_COVERAGE_NOT_CHECKED"
    assert rejected.value.details["expected_status"] == "blocked"


def test_guarded_recipe_cannot_support_additional_goal_with_existing_scope_records():
    run = fixture_run()
    run.goals.append(
        AnalysisGoal(
            id="scope_c",
            description="Verify a third scope",
            required_capabilities=["comparison"],
        )
    )
    claimed = conclusion()
    claimed.goal_outcomes.append(
        GoalOutcome(goal_id="scope_c", status="supported", step_indices=[1])
    )
    with pytest.raises(InvalidBinding, match="only steps recorded for this goal"):
        validate_outcomes(run, claimed)


def test_projection_ignores_inventory_labels_not_from_the_gated_producer():
    run = fixture_run()
    run.steps[1].result.validation.append(
        ValidationResult(
            validator=INVENTORY_VALIDATOR,
            status="pass",
            code="INVENTORY_COVERAGE_VERIFIED",
            message="Unbound claim",
            details={"goal_id": B, "scope": {"product": "B", "warehouse": "W1"}},
        )
    )
    viewed = run_response(run)
    assert [
        entry.goal_id
        for entry in viewed.verified_checks
        if entry.validator == INVENTORY_VALIDATOR
    ] == [A]
    assert [entry.code for entry in viewed.unverified_or_missing] == [
        "SKIPPED",
        "INVENTORY_LOCATIONS_UNVERIFIED",
        "STEP_NOT_EXECUTED",
    ]
    blocked, skipped = viewed.unverified_or_missing[1:]
    assert blocked.observed_count == 1 and blocked.scope == {
        "product": "B",
        "warehouse": "W1",
    }
    assert blocked.disposition == "blocked" and skipped.disposition == "blocked"
    assert skipped.step_id == "r1_follow_up_b" and skipped.goal_id == B
    assert "verified_checks" not in run.model_dump()
    assert "unverified_or_missing" not in run.model_dump()


def test_projected_missing_check_distinguishes_running_and_stopped():
    run = fixture_run()
    run.steps.clear()
    run.query_attempts.clear()
    run.running = RunningJob(kind="pipeline")
    before = run_response(run)
    assert all(entry.disposition is None for entry in before.unverified_or_missing)
    run.running = None
    run.status = "failed"
    after = run_response(run)
    assert [
        entry.goal_id
        for entry in after.unverified_or_missing
        if entry.code == "INVENTORY_COVERAGE_NOT_CHECKED"
    ] == [A, B]
    assert all(
        entry.disposition == "blocked"
        for entry in after.unverified_or_missing
        if entry.goal_id
    )


async def test_mcp_completion_read_and_rest_revision_share_server_evidence(
    cube_meta, tmp_path, monkeypatch
):
    provider = FakeProvider(cube_meta)
    store = MemoryRunStore()
    settings = Settings(
        cube_api_url="http://cube.example",
        cube_instance="local",
        cube_api_secret="test-cube-secret-fixed",
        allow_service_credentials=True,
        database_url="memory",
        recipes_dir=str(tmp_path),
    )
    client = AgentTestClient(create_app(settings, provider, store=store))
    run = fixture_run()
    run.caller = CallerInfo.model_validate(client.get("/me").json())
    await store.save(run)

    async def call(method, path, **kwargs):
        return client.request(method, path, **kwargs).json()

    monkeypatch.setattr(server, "_call", call)
    proposed = conclusion()
    wrong = proposed.model_copy(deep=True)
    wrong.goal_outcomes[1].status = "supported"
    wrong.goal_outcomes[1].step_indices = [1]
    rejected = await server.complete_run(RUN_ID, wrong)
    assert (
        rejected["error"]["details"]["check_code"] == "INVENTORY_LOCATIONS_UNVERIFIED"
    )
    assert (await server.get_run(RUN_ID))["next"]["tool"] == "complete_run"
    completed = await server.complete_run(RUN_ID, proposed)
    loaded = await server.get_run(RUN_ID, wait=True)
    for key in ("verified_checks", "unverified_or_missing"):
        assert completed[key] == loaded[key]
    assert [
        (item["goal_id"], item["observed_count"])
        for item in loaded["unverified_or_missing"]
        if item["observed_count"] is not None
    ] == [(B, 1)]
    persisted = await store.get(RUN_ID)
    assert "verified_checks" not in persisted.model_dump()
    assert [
        (item.goal_id, item.status) for item in persisted.conclusion.goal_outcomes
    ] == [(A, "supported"), (B, "blocked")]
    revision = client.post(
        f"/runs/{RUN_ID}/conclusion-reviews",
        json={
            "base_revision": 0,
            "reason": "Try to substitute A evidence",
            "conclusion": wrong.model_dump(mode="json"),
        },
    )
    assert (
        revision.status_code == 400
        and revision.json()["error"]["details"]["expected_status"] == "blocked"
    )
    assert (await store.get(RUN_ID)).conclusion_history == []
    persisted.error = {"code": "FIXTURE_FAILURE", "message": "Test failure"}
    await store.save(persisted)
    error = await server.get_run(RUN_ID, wait=True)
    assert error["status"] == "failed"
    for key in ("verified_checks", "unverified_or_missing"):
        assert error[key] == loaded[key]
    assert provider.calls == 0
