import { expect, test } from "../fixtures/offline-console";

const run = { id: "coverage-run", origin: "mcp", plan: { question: "비공개 고객의 판매 변화와 예측", scope: {} },
  goals: [
    { id: "sales", description: "판매 변화 확인", semantic_refs: [], required_capabilities: [] },
    { id: "forecast", description: "다음 기간 예측", semantic_refs: [], required_capabilities: ["forecast"] },
  ], steps: [], caller: { subject: "alice", groups: [] }, shared_with: [], validation: [], status: "completed",
  conclusion: { answer: "판매만 확인했습니다. 예측 방법은 등록되지 않았습니다.", findings: [], limitations: [], goal_outcomes: [
    { goal_id: "sales", status: "supported", step_indices: [], reason: "" },
    { goal_id: "forecast", status: "unsupported", step_indices: [], reason: "등록된 예측 방법이 없습니다.", reason_code: "method_missing" },
  ] }, created_at: "2026-10-07T00:00:00Z" };

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("decision-layer.locale", "ko"));
  await page.route("**/api/me", route => route.fulfill({ json: { subject: "alice" } }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [], hierarchies: {} } }));
  await page.route("**/api/methods", route => route.fulfill({ json: [] }));
  await page.route("**/api/runs/coverage-run", route => route.fulfill({ json: run }));
});

test("unresolved questions remain visible without a public proposal action", async ({ page }, info) => {
  await page.goto("/runs/coverage-run");
  const unresolved = page.getByRole("region", { name: "아직 답하지 못한 질문" });
  await expect(unresolved).toContainText("다음 기간 예측");
  await expect(unresolved).not.toContainText("판매 변화 확인");
  await expect(unresolved.getByText("등록된 예측 방법이 없습니다.")).toBeVisible();
  await expect(unresolved.getByRole("button", { name: "분석 방법 제안" })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath("question-coverage.png"), fullPage: true });
});

test("fully answered questions do not duplicate the conclusion and graph", async ({ page }) => {
  await page.route("**/api/runs/coverage-run", route => route.fulfill({ json: { ...run,
    conclusion: { ...run.conclusion, goal_outcomes: run.goals.map(goal => ({
      goal_id: goal.id, status: "supported", step_indices: [], reason: "" })),
    },
  } }));
  await page.goto("/runs/coverage-run");
  await expect(page.getByRole("region", { name: "아직 답하지 못한 질문" })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "분석 답변" })).toBeVisible();
});

test("missing outcomes are not silently treated as answered", async ({ page }) => {
  await page.route("**/api/runs/coverage-run", route => route.fulfill({ json: { ...run,
    conclusion: { ...run.conclusion, goal_outcomes: [] },
  } }));
  await page.goto("/runs/coverage-run");
  await expect(page.getByRole("region", { name: "아직 답하지 못한 질문" })).toContainText("판매 변화 확인");
  await expect(page.getByRole("region", { name: "아직 답하지 못한 질문" })).toContainText("다음 기간 예측");
});

test("graph distinguishes the Recipe invocation from following analysis", async ({ page }, info) => {
  const ref = "cube://sample/orders/sales";
  const result = { status: "success",  provides: ["metric_lookup"],
    primary: { type: "table", data: [{ [ref]: 10 }] }, artifacts: [], warnings: [], validation: [],
    provenance: { method: "method://query/aggregate@1.0.0", semantic_refs: [ref], queries: [] } };
  const procedureStep = { id: "first", method: "query.aggregate", bindings: { metric: ref }, params: {}, purpose: "정해진 판매 조회" };
  const followingStep = { ...procedureStep, id: "second", purpose: "후속 확인", exploration: true };
  const reference = "recipe://sales-review@1.0.0";
  await page.route("**/api/runs/coverage-run", route => route.fulfill({ json: { ...run,
    plan: { ...run.plan, recipe: reference },
    recipe_snapshot: { name: "sales-review", version: "1.0.0", mode: "pipeline",
      semantic_scope: { primary_metric: ref, related_metrics: [] }, steps: [procedureStep], allowed_methods: [] },
    recipe_invocation: { id: "recipe_1", completed: true, recipe: reference, goal_ids: ["sales"], step_ids: ["first"] },
    steps: [
      { step: procedureStep, result, invocation_id: "recipe_1" },
      { step: followingStep, result: { ...result, primary: { type: "table", data: [{ [ref]: 25 }] } } },
    ] } }));
  await page.goto("/runs/coverage-run");
  const graph = page.getByRole("region", { name: "실행 그래프" }).first();
  const detail = page.locator("#run-step-detail");
  await expect(graph.getByRole("heading", { name: "Recipe 실행 경로" })).toBeVisible();
  await graph.getByRole("button", { name: /1단계 .* 결과 보기/ }).click();
  await expect(detail).toContainText("정해진 판매 조회");
  await expect(detail.getByRole("cell", { name: "10" })).toBeVisible();
  await expect(graph.getByRole("button", { name: /2단계 .* 결과 보기/ })).toContainText("추가 분석");
  await graph.getByRole("button", { name: /2단계 .* 결과 보기/ }).click();
  await expect(detail).toContainText("후속 확인");
  await expect(detail.getByRole("cell", { name: "25" })).toBeVisible();
  await expect(graph.locator('.react-flow__edge[data-id="run:0>run:1"]')).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath("invocation-and-exploration.png"), fullPage: true });
});
