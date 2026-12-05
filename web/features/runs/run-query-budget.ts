import type { Run } from "@/lib/api";

interface ExecutionIssue {
  code: string;
  details?: Record<string, unknown>;
}

function isQueryLimit(issue: ExecutionIssue | null | undefined): issue is ExecutionIssue {
  return issue?.code === "QUERY_BUDGET_EXCEEDED" ||
    (issue?.code === "RUN_LIMIT_EXCEEDED" && issue.details?.kind === "query_budget");
}

export function queryBudgetStop(run: Run): { limit: number | null; step: number | null } | null {
  if (run.running) return null;
  const last = run.steps.at(-1);
  const check = last?.result.validation.find(item => item.status === "fail" && isQueryLimit(item));
  const query = last?.skill?.queries.at(-1)?.error;
  const issue = [run.error, check, query].find(isQueryLimit);
  if (!issue) return null;

  const savedStepId = issue.details?.step_id;
  const id = typeof savedStepId === "string" ? savedStepId : issue === run.error ? null : last?.step.id;
  const plannedIndex = id && run.recipe_snapshot?.mode === "pipeline"
    ? run.recipe_snapshot.steps.findIndex((item, index) => {
        const plannedId = item.id || `step_${index + 1}`;
        return (run.recipe_invocation?.step_id_map?.[plannedId] ?? plannedId) === id;
      })
    : -1;
  const recordedIndex = id ? run.steps.findIndex(item => item.step.id === id) : -1;
  const step = plannedIndex >= 0 ? plannedIndex + 1
    : recordedIndex >= 0 ? recordedIndex + 1
    : issue !== run.error && last ? run.steps.length : null;
  const rawLimit = issue.details?.limit;
  const limit = typeof rawLimit === "number" && Number.isInteger(rawLimit) && rawLimit > 0 ? rawLimit : null;
  return { limit, step };
}
