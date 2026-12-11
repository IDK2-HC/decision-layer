import type { Run, Validation } from "@/lib/api";

export type RunIssue = {
  source: "budget" | "run" | "step" | "skill_query" | "validation";
  stepIndex: number | null;
  code?: string;
  message: string;
  severity: "error" | "warning";
};

export function collectRunIssues(run: Run, options: {
  budgetMessage: string | null; budgetStep: number | null; runtime: (message: string) => string;
  isRoutine?: (message: string) => boolean;
  validationMessage?: (item: Validation) => string;
}): RunIssue[] {
  const { budgetMessage, budgetStep, runtime, isRoutine, validationMessage = item => runtime(item.message) } = options;
  const issues: RunIssue[] = [];
  if (budgetMessage) issues.push({ source: "budget", stepIndex: budgetStep == null ? null : budgetStep - 1, message: budgetMessage, severity: "error" });
  else if (run.error) issues.push({ source: "run", stepIndex: null, code: run.error.code, message: runtime(run.error.message), severity: "error" });

  run.steps.forEach((record, stepIndex) => {
    const failed = record.result.status === "failed" || record.result.status === "refused";
    for (const item of record.result.validation ?? []) {
      if (item.status === "pass" || (budgetMessage && item.code === "QUERY_BUDGET_EXCEEDED")) continue;
      issues.push({ source: "validation", stepIndex, code: item.code, message: validationMessage(item), severity: item.status === "fail" ? "error" : "warning" });
    }
    for (const message of record.result.warnings ?? []) {
      if (isRoutine?.(message)) continue;
      issues.push({ source: "step", stepIndex, message: runtime(message), severity: failed ? "error" : "warning" });
    }
    for (const query of record.skill?.queries ?? []) {
      if (!query.error) continue;
      issues.push({ source: "skill_query", stepIndex, code: query.error.code, message: runtime(query.error.message), severity: failed ? "error" : "warning" });
    }
  });
  for (const item of run.validation ?? []) {
    if (item.status === "fail" && !(budgetMessage && item.code === "QUERY_BUDGET_EXCEEDED")) {
      issues.push({ source: "validation", stepIndex: null, code: item.code, message: validationMessage(item), severity: "error" });
    }
  }
  const distinct = new Map<string, RunIssue>();
  for (const issue of issues) {
    const key = `${issue.stepIndex}:${issue.message.trim()}`;
    if (!distinct.has(key) || (issue.severity === "error" && distinct.get(key)?.severity === "warning")) distinct.set(key, issue);
  }
  return [...distinct.values()];
}
