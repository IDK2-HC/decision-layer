import assert from "node:assert/strict";
import test from "node:test";
import { collectRunIssues } from "../../features/runs/run-issues.ts";

const cube = "Cube error: The query limit has been exceeded.";
const run = { error: null, status: "failed", steps: [{ result: { status: "failed", warnings: [cube], validation: [] } }], validation: [] };
const options = { budgetMessage: null, budgetStep: null, runtime: message => message };

test("step failures appear even when the Run has no top-level error", () => {
  assert.deepEqual(collectRunIssues(run, options), [{ source: "step", stepIndex: 0, message: cube, severity: "error" }]);
});

test("budget details replace the general error and steps suppress routine duplicate notices", () => {
  const changed = { ...run, error: { code: "QUERY_BUDGET_EXCEEDED", message: "generic" }, steps: [
    { result: { status: "success", warnings: [cube, "notice", cube], validation: [] } },
  ] };
  const issues = collectRunIssues(changed, { ...options, budgetMessage: "Step 1 used its quota", budgetStep: 1, isRoutine: message => message === "notice" });
  assert.deepEqual(issues.map(issue => [issue.source, issue.stepIndex, issue.severity, issue.message]), [
    ["budget", 0, "error", "Step 1 used its quota"],
    ["step", 0, "warning", cube],
  ]);
});
