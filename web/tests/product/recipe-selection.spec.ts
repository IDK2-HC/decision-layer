import { expect, test } from "../fixtures/offline-console";

const metric = "cube://test/orders/revenue";
const category = "cube://test/products/category";
const store = "cube://test/orders/store";
const path = [{ member: category, value: "Alpha" }];
const target = [{ member: store, value: "42" }];
const source = (step_id: string, project: string) => ({ source: "step", step_id, output: "ranked_groups", select: "first", project });
const methods = [{ name: "query.drilldown", version: "2.0.0", kind: "query", description: "", roles: { metric: { kind: "measure", required: true }, dimensions: { kind: "dimension", required: true, multiple: true } }, parameters: { drill_path: { type: "drill_path", default: [], required: false }, top_n: { type: "integer", default: 10, required: false } }, selection_outputs: ["ranked_groups"] },
  { name: "query.peer_comparison", version: "1.0.0", kind: "query", description: "", roles: { metric: { kind: "measure", required: true } }, parameters: { subject: { type: "drill_path", required: true, ui_group: "basic" }, peers: { type: "drill_path", default: [], required: false, ui_group: "basic" } } }];
const steps = [
  { id: "groups", method: "query.drilldown", purpose: "최고 부문 찾기", bindings: { metric, dimensions: [category, store] }, params: { drill_path: [] } },
  { id: "members", method: "query.drilldown", purpose: "선택한 부문의 최고 매장 찾기", bindings: { metric, dimensions: [category, store] }, params: { drill_path: path } },
  { id: "compare", method: "query.peer_comparison", purpose: "선택한 매장 비교", bindings: { metric }, params: { subject: target, peers: path } },
];
const recipe = { name: "rule-test", version: "1.0.0", description: "최고 부문과 매장을 찾아 비교", status: "draft", routing: { use_for: [], do_not_use_for: [] }, semantic_scope: { primary_metric: metric, related_metrics: [], preferred_dimensions: [], required_filters: [] }, mode: "pipeline", steps, allowed_methods: [], validators: [], limits: { max_steps: 12, max_queries: 30 } };
const result = { status: "success", primary: null, artifacts: [], validation: [], warnings: [], provenance: { semantic_refs: [], queries: [] } };

test.beforeEach(async ({ page }) => {
  await page.route("**/api/me", route => route.fulfill({ json: { subject: "alice" } }));
  await page.route("**/api/methods", route => route.fulfill({ json: methods }));
  await page.route("**/api/sources/current/readiness", route => route.fulfill({ json: { metrics: [] } }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [{ ref: metric, kind: "measure", title: "매출" }, { ref: category, kind: "dimension", data_type: "string", title: "부문" }, { ref: store, kind: "dimension", data_type: "string", title: "매장" }], hierarchies: {} } }));
  await page.route("**/api/runs/rules-test", route => route.fulfill({ json: { id: "rules-test", plan: { question: "최고 부문과 매장을 비교해줘", scope: { date_range: ["2026-01-01", "2026-01-31"] } }, steps: steps.map(step => ({ step, method: `method://${step.method}@1.0.0`, result, started_at: "2026-01-01T10:00:00Z", finished_at: "2026-01-01T10:00:01Z" })), caller: { subject: "alice" }, shared_with: [], status: "completed", validation: [], created_at: "2026-01-01T10:00:00Z" } }));
  await page.route("**/api/runs/rules-test/recipe-candidate?*", route => route.fulfill({ json: { recipe, source_run_id: "rules-test", selected_steps: [0, 1, 2], review_notes: ["Fixed groups require review"] } }));
});

test("Run opens an editable Recipe proposal without persisting anything", async ({ page }, info) => {
  const writes: string[] = [];
  page.on("request", request => {
    if (request.method() !== "GET" && request.url().includes("/api/")) writes.push(request.url());
  });
  await page.goto("runs/rules-test");
  await page.getByRole("link", { name: "이 Run으로 Recipe 만들기", exact: true }).click();
  await expect(page).toHaveURL(/\/recipes\/new/);
  await expect(page.getByRole("heading", { name: "새 분석 절차", exact: true })).toBeVisible();
  await expect(page.locator('.react-flow__node[data-id^="step:"]')).toHaveCount(3);
  expect(writes).toEqual([]);
  await page.screenshot({ path: info.outputPath("recipe-from-run.png"), fullPage: true });
});

test("the natural editor requires reconnecting a receiving instruction before deleting its source", async ({page}) => {
  const dynamic = { ...recipe, authoring:"natural", steps: steps.map((step, i) => i === 1
    ? { ...step, purpose: step.purpose + "\n[[step:groups]]", params: {} } : step) };
  await page.route("**/api/recipes/rule-test/edit", route => route.fulfill({json:dynamic}));
  await page.goto("recipes/rule-test/edit");
  const nodes = page.locator('.react-flow__node[data-id^="step:"]');
  await expect(nodes).toHaveCount(3);
  await nodes.first().click();
  await page.getByRole("button", {name:"단계 삭제", exact:true}).click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText("이전 결과를 참조하는 단계");
  await expect(nodes).toHaveCount(3);
});

test("a published legacy Recipe still displays links from recorded typed inputs", async ({page}) => {
  const dynamic = { ...recipe, status:"published", steps: steps.map((step, index) => index === 1
    ? { ...step, params: { drill_path: source("groups", "path") } } : step) };
  await page.route("**/api/recipes/rule-test", route => route.fulfill({json:dynamic}));
  await page.goto("recipes/rule-test");
  await expect(page.locator('.react-flow__node[data-id^="step:"]')).toHaveCount(3);
  await expect(page.locator(".react-flow")).toBeVisible();
  await expect(page.locator('path[id="narrow:0:1:drill_path"]')).toHaveAttribute("d", /^M.+ C/);
  await expect(page.getByRole("button", {name:"Recipe 편집", exact:true})).toHaveCount(0);
});

test("the schedule request hands off to the configured local MCP client", async ({ page }) => {
  await page.route("**/api/recipes/rule-test", route => route.fulfill({ json: { ...recipe, status: "published" } }));
  await page.goto("/recipes/rule-test");
  await page.getByRole("button", { name: "실행", exact: true }).click();
  await page.getByRole("dialog", { name: "실행", exact: true }).getByRole("button", { name: "정기 실행 등록" }).click();
  const dialog = page.getByRole("dialog", { name: "정기 실행 등록" });
  await dialog.getByLabel("요일").selectOption({ label: "수요일" });
  await dialog.getByLabel("시간", { exact: true }).fill("14:30");

  const claude = new URL((await dialog.getByRole("link", { name: "Claude Code에서 열기" }).getAttribute("href"))!);
  const codex = new URL((await dialog.getByRole("link", { name: "Codex에서 열기" }).getAttribute("href"))!);
  const request = codex.searchParams.get("prompt");
  expect(claude.protocol).toBe("claude:");
  expect(codex.protocol).toBe("codex:");
  expect(claude.searchParams.get("q")).toBe(request);
  expect(request).toContain("수요일 14:30");
  expect(request).toContain("rule-test");
  expect(request).toContain(new URL("/mcp", page.url()).href);
  expect(request).not.toMatch(/share_run/);

  await dialog.getByLabel("실행 주기").selectOption("daily");
  await expect(dialog.getByLabel("요일")).toHaveCount(0);
  const daily = new URL((await dialog.getByRole("link", { name: "Codex에서 열기" }).getAttribute("href"))!);
  expect(daily.searchParams.get("prompt")).toContain("매일 14:30");
});
