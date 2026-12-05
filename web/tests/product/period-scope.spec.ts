import { expect, test } from "../fixtures/offline-console";

test("a waiting Run hands its period decision to the Agent without resuming in Web", async ({ page }, info) => {
  await page.addInitScript(() => localStorage.setItem("decision-layer.locale", "ko"));
  const run: Record<string, unknown> = {
    id: "period-waiting", origin: "mcp", status: "open", steps: [], caller: { subject: "alice", groups: [] }, shared_with: [], validation: [],
    created_at: "2026-10-01T10:00:00Z", plan: { question: "상품 부문별 매출을 분석해줘", scope: { period: { mode: "unresolved" } } },
    needs_input: { field: "period", reason_code: "PERIOD_UNRESOLVED", question: "Choose an analysis period.", allow_all: false, max_period_days: 366 }, scope_revision: 2,
  };
  await page.route("**/api/me", route => route.fulfill({ json: { subject: "alice" } }));
  await page.route("**/api/methods", route => route.fulfill({ json: [] }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [], hierarchies: {} } }));
  await page.route("**/api/runs/period-waiting", route => route.fulfill({ json: run }));
  let submissions = 0;
  await page.route("**/api/runs/period-waiting/scope", route => {
    submissions++;
    return route.abort();
  });
  await page.goto("/runs/period-waiting");
  await expect(page.getByRole("button", { name: "AI에서 계속", exact: true })).toBeVisible();
  await expect(page.getByLabel("시작일", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "이 기간으로 계속" })).toHaveCount(0);
  await page.screenshot({ path: info.outputPath("period-agent-handoff.png"), fullPage: true });
  await expect(page).toHaveURL(/\/runs\/period-waiting$/);
  expect(submissions).toBe(0);
});

test("old Run does not invent period-selection provenance", async ({ page }) => {
  await page.route("**/api/me", route => route.fulfill({ json: { subject: "other" } }));
  await page.route("**/api/methods", route => route.fulfill({ json: [] }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [], hierarchies: {} } }));
  await page.route("**/api/runs/old-period", route => route.fulfill({ json: {
    id: "old-period", plan: { scope: {} }, status: "completed", steps: [{
      step: { id: "historical", method: "query.total", bindings: {}, params: {} },
      result: { status: "success", artifacts: [], warnings: [], validation: [], provenance: { semantic_refs: [], queries: [] } },
    }], caller: { subject: "alice", groups: [] }, shared_with: [], validation: [], created_at: "2026-10-01T10:00:00Z",
  } }));
  await page.goto("/runs/old-period");
  const overview = page.getByLabel("질문과 실행 정보", { exact: true });
  await expect(overview).not.toContainText(/전체 기간|요청에서 지정/);
  await page.getByRole("tab", { name: "사용한 설정" }).click();
  await expect(page.getByRole("tabpanel")).toContainText("기간 선택 기록 없음");
  await expect(page.getByRole("heading", { name: "분석 기간을 정해 주세요" })).toHaveCount(0);
});
