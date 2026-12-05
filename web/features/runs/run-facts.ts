import type { Run } from "@/lib/api";

const periodSources: Record<string, string> = {
  caller: "Specified in the request",
  conversation: "Carried over from the conversation",
  ai_proposal: "AI-proposed period",
  organization_default: "Organization default period",
};

export function runPeriod(run: Run) {
  const scope = run.plan.scope;
  if (scope.period?.mode === "unresolved") return null;
  const resolution = run.scope_resolution;
  const evaluation = resolution?.evaluation_week;
  const dates = evaluation ?? scope.date_range ?? scope.period?.date_range;
  if (!dates && scope.period?.mode !== "all") return null;

  const unit = evaluation ? resolution?.evaluation_unit : undefined;
  const defaults = run.recipe_snapshot?.default_scope;
  const source = resolution?.source === "recipe_default"
    ? defaults?.date_range || defaults?.period ? "Recipe default period" : "Selected automatically"
    : (resolution?.source && periodSources[resolution.source]) || null;
  return {
    label: unit === "week" ? "Evaluation week" : unit === "month" ? "Evaluation month" : "Analysis period",
    dates,
    source,
  };
}

export function recordedQueryCount(run: Run) {
  const attempts = (run.query_attempt_baseline ?? 0) + (run.query_attempts?.length ?? 0);
  const recorded = run.steps.reduce((count, step) => count + step.result.provenance.queries.length, run.validation_queries?.length ?? 0);
  return Math.max(attempts, recorded);
}
