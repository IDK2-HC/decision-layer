"""Request models shared by the REST API and the MCP server."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from .core.ids import SemanticRefStr
from .core.periods import PeriodChoice, checked_range
from .core.titles import RunTitle
from .recipes.drift import CatalogReview

from .core.models import AgentSelectionChoice, AnalysisGoal, DatasetSpec, DirectCalculationRequest, ExecutionAuthor, Filter, PlannedRecipeHandoff, Recipe, RecipeReview, RecipeSelection, RunConclusion, SemanticRequirement, SemanticModelDraft, StepSelectionSource, TimeScope


class ScopeIn(BaseModel):
    period: PeriodChoice | None = None
    date_range: tuple[str, str] | None = None
    time_dimension: str | None = None
    filters: list[Filter] = Field(default_factory=list)
    inputs: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_period(self):
        if self.date_range is not None:
            checked_range(self.date_range)
            if self.period is not None and (self.period.mode != "range" or self.period.date_range != self.date_range):
                raise ValueError("period and date_range conflict")
        return self

    def as_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_unset=True)

    def confirmed_dates(self) -> tuple[str, str] | None:
        if self.period is None:
            return self.date_range
        if self.period.mode == "range" and self.period.source != "ai_proposal":
            return self.period.date_range
        return None


class DirectCubeTime(TimeScope):
    model_config = ConfigDict(extra="forbid")
    date_range: tuple[str, str]


class DirectCubeSpec(DatasetSpec):
    model_config = ConfigDict(extra="forbid")
    grain: Literal["aggregate"] = "aggregate"
    entity: None = None
    measures: list[SemanticRefStr] = Field(min_length=1)
    time: DirectCubeTime
    limit_rows: int = Field(default=100, ge=1, le=1000)

    @model_validator(mode="after")
    def aggregate_scope(self):
        checked_range(self.time.date_range)
        if self.time.granularity and self.time.dimension in self.dimensions:
            raise ValueError("Use either the raw date dimension or its time bucket as a grouping.")
        if len(set(self.measures)) != len(self.measures) or len(set(self.dimensions)) != len(self.dimensions):
            raise ValueError("Select each measure and dimension once.")
        return self


class DirectCubeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str | None = Field(default=None, min_length=1, pattern=r"\S")
    run_id: str | None = Field(default=None, min_length=1)
    title: RunTitle | None = None
    space: str | None = None
    author: ExecutionAuthor | None = None
    spec: DirectCubeSpec


class MethodRunRequest(BaseModel):
    title: RunTitle | None = None
    method_version: str | None = None
    author: ExecutionAuthor | None = None
    question: str | None = None
    bindings: dict[str, str | list[str]] = Field(default_factory=dict)
    measures: dict[str, str | list[str]] = Field(default_factory=dict)
    dimensions: dict[str, str | list[str]] = Field(default_factory=dict)
    entity: str | None = None
    filters: list[Filter] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    scope: ScopeIn = Field(default_factory=ScopeIn)


class RunStartRequest(BaseModel):
    title: RunTitle | None = None
    space: str | None = Field(default=None, min_length=1, max_length=128)
    guide: str | None = None
    author: ExecutionAuthor | None = None
    recipe: str | None = None                      # name, name@version or recipe://name@version
    question: str | None = None
    scope: ScopeIn = Field(default_factory=ScopeIn)
    goals: list[AnalysisGoal] = Field(default_factory=list, max_length=12)
    recipe_selection: RecipeSelection | None = None
    recipe_review: list[RecipeReview] = Field(default_factory=list, max_length=5)
    interactive: bool = False


class RunUseRecipeRequest(BaseModel):
    recipe: str
    selection: RecipeSelection
    inputs: dict[str, Any] = Field(default_factory=dict)


class RunScopeRequest(BaseModel):
    scope: ScopeIn
    base_revision: int = Field(ge=0)


class RecipeViewResponse(Recipe):
    handoffs: list[PlannedRecipeHandoff] = Field(default_factory=list)


RecipeViewResponse.model_rebuild()


class RecipeTrialEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(min_length=1, max_length=128)
    scope: ScopeIn


class RecipeSaveRequest(BaseModel):
    recipe: Recipe
    base_version: str | None = None
    note: str | None = Field(default=None, max_length=500)
    trial: RecipeTrialEvidence | None = None
    catalog_review: CatalogReview | None = None
    expected_plan_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class RecipeRestoreRequest(BaseModel):
    base_version: str


class RecipeYamlRequest(BaseModel):
    yaml: str


class RecipePreviewRequest(BaseModel):
    recipe: Recipe
    step_index: int = Field(ge=0)
    scope: ScopeIn = Field(default_factory=ScopeIn)
    draft_trial: bool = False


class RecipeConfigureRequest(BaseModel):
    recipe: Recipe
    step_index: int = Field(ge=0)
    reset_parameters: list[str] = Field(default_factory=list)


class RunStepRequest(BaseModel):
    method_version: str | None = None
    author: ExecutionAuthor | None = None
    id: str | None = None
    method: str
    purpose: str | None = Field(default=None, max_length=600)
    bindings: dict[str, Any] = Field(default_factory=dict)
    measures: dict[str, str | list[str]] = Field(default_factory=dict)
    dimensions: dict[str, str | list[str]] = Field(default_factory=dict)
    entity: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    selection_choices: dict[str, AgentSelectionChoice] = Field(default_factory=dict)
    goal_ids: list[str] = Field(default_factory=list)
    exploration: bool = False


class RecipeSearchRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    goals: list[AnalysisGoal] = Field(default_factory=list, max_length=12)
    inputs: dict[str, Any] = Field(default_factory=dict)
    limit: int = Field(default=20, ge=1, le=50)


class MethodProposalRequest(BaseModel):
    goal_id: str
    title: str = Field(min_length=1, max_length=120)
    public_question: str = Field(min_length=1, max_length=1000)
    expected_result: str = Field(min_length=1, max_length=1000)


class RunCompleteRequest(BaseModel):
    summary: str | None = None
    conclusion: RunConclusion | None = None
    author: ExecutionAuthor | None = None
    calculations: list[DirectCalculationRequest] | None = Field(default=None, max_length=8)


class RunTitleRequest(BaseModel):
    model_config = {"extra": "forbid"}
    title: RunTitle
    base_revision: int = Field(ge=0)

class RunConclusionReview(BaseModel):
    model_config = {"extra": "forbid"}
    conclusion: RunConclusion
    base_revision: int = Field(ge=0)
    reason: str = Field(min_length=1, max_length=1200, pattern=r"\S")
    author: ExecutionAuthor | None = None

class RunShareRequest(BaseModel):
    subjects: list[str] = Field(default_factory=list)   # [] = private again


class RemediationCreateRequest(BaseModel):
    model_config = {"extra": "forbid"}
    goal_id: str
    reason: str = Field(min_length=1, max_length=600)
    evidence: str = Field(min_length=1, max_length=1200)
    proposal: str = Field(min_length=1, max_length=600)
    requirements: list[SemanticRequirement] = Field(min_length=1, max_length=12)
    model_drafts: list[SemanticModelDraft] = Field(default_factory=list, max_length=3)
    related_goal_ids: list[str] = Field(default_factory=list, max_length=12)


class RemediationReviewRequest(BaseModel):
    model_config = {"extra": "forbid"}
    base_revision: int = Field(ge=0)
    decision: Literal["confirmed", "dismissed"]
    note: str = Field(min_length=1, max_length=600)
    requirements: list[SemanticRequirement] = Field(min_length=1, max_length=12)


class RemediationCheckRequest(BaseModel):
    base_revision: int = Field(ge=0)


class RemediationRetryRequest(RunStartRequest):
    base_revision: int = Field(ge=0)


class BlockedAnalysisRequest(BaseModel):
    title: RunTitle | None = None
    model_config = {"extra": "forbid"}
    run_id: str | None = None
    question: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    goals: list[AnalysisGoal] = Field(min_length=1, max_length=12)
    conclusion: RunConclusion
    semantic_gaps: list[RemediationCreateRequest] = Field(default_factory=list, max_length=12)
    scope: ScopeIn = Field(default_factory=ScopeIn)
    author: ExecutionAuthor | None = None
