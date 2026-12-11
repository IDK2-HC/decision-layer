import { test, expect } from "../fixtures/offline-console";

const objects = [
  { ref: "cube://local/ecom_order/return_rate", title: "반품률", description: "전체 주문 중 반품된 주문 비율", kind: "measure", data_type: "number", metric_kind: "ratio", ratio_parts: ["cube://local/ecom_order/returned_orders", "cube://local/ecom_order/orders"], entity: "cube://local/ecom_order/order_id", public: true },
  { ref: "cube://local/ecom_order/revenue", title: "매출", description: "완료 주문의 총 결제 금액", kind: "measure", data_type: "number", metric_kind: "additive", entity: "cube://local/ecom_order/order_id", public: true },
  { ref: "cube://local/ecom_order/shipping_days", title: "배송 소요일", kind: "measure", data_type: "number", metric_kind: "average", entity: "cube://local/ecom_order/order_id", public: true },
  { ref: "cube://local/ecom_order/category", title: "상품 카테고리", kind: "dimension", data_type: "string", public: true },
  { ref: "cube://local/ecom_order/created_at", title: "주문일", kind: "time_dimension", data_type: "time", public: true },
];

const recipe = {
  authoring: "natural", name: "revenue-review", title: "매출 변화 정리", version: "1.0.0",
  description: "매출 변화를 살펴보기", mode: "pipeline", status: "published",
  routing: { use_for: [], do_not_use_for: [] },
  semantic_scope: { primary_metric: objects[1].ref, related_metrics: [], preferred_dimensions: [], required_filters: [] },
  steps: [{ id: "trend", method: "query.trend", bindings: { metric: "$scope.primary_metric" }, params: {}, purpose: "주문일 기준 매출 추이를 확인한다." }],
  compiled_plan: { handoffs: [], steps: [] },
  allowed_methods: [], validators: [], limits: { max_steps: 4, max_queries: 10 },
};

const readiness = {
  provider: "cube", instance: "local", note: "Readiness follows Cube metadata.",
  metrics: objects.filter((object) => object.kind === "measure").map((metric) => ({
    metric,
    checks: {
      decomposition: { status: metric.metric_kind === "ratio" ? "ready" : "not_applicable", parts: metric.ratio_parts ?? [], impact: null },
      time: { status: metric.title === "배송 소요일" ? "missing" : "ready", dimensions: metric.title === "배송 소요일" ? [] : ["cube://local/ecom_order/created_at"], impact: metric.title === "배송 소요일" ? "시간 추이 분석을 사용할 수 없습니다." : null },
      entity_key: { status: "ready", ref: metric.entity, impact: null },
    },
  })),
};

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("decision-layer.locale", "ko"));
  await page.route("**/api/methods",route => route.fulfill({json:[{name:"analysis.metric_lookup",version:"1.0.0",implementation:"skill",agent_executable:true,description:"지표 조회",roles:{metric:{kind:"measure",required:true}},parameters:{},outputs:["table"]}]}));
  await page.route("**/api/semantic/catalog", (route) => route.fulfill({ json: { provider: "cube", instance: "local", objects, hierarchies: {}, discovered_at: new Date().toISOString() } }));
  await page.route("**/api/sources/current/readiness", (route) => route.fulfill({ json: readiness }));
  await page.route("**/api/methods/query.*", async (route) => {
    const name = new URL(route.request().url()).pathname.split("/").at(-1) ?? "query.trend";
    await route.fulfill({ json: { name, version: "1.0.0", kind: "query", description: "Metric analysis", roles: { metric: { kind: "measure", required: true, multiple: false, description: "Metric to analyze" } }, parameters: {}, execution: "semantic_pushdown",  outputs: ["time_series"] } });
  });
});

test("root opens Recipes and a catalog metric starts a prefilled Recipe", async ({ page }, info) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/recipes$/);
  await expect(page.getByRole("heading", { name: /Recipes|분석 절차/ })).toBeVisible();
  await page.goto("/catalog");
  await expect(page.getByRole("heading", { name: "Cube 카탈로그" })).toBeVisible();
  await page.screenshot({ path: info.outputPath("catalog.png"), fullPage: true });
  await expect(page.getByRole("button", { name: /반품률/ })).toBeVisible();
  await page.getByLabel("필드 검색").fill("배송");
  await expect(page.getByRole("button", { name: /배송 소요일/ })).toBeVisible();
  await page.getByRole("button", { name: /배송 소요일/ }).click();
  await expect(page.getByText("확인되지 않음", { exact: true })).toBeVisible();
  await page.getByLabel("필드 검색").fill("");
  await page.getByRole("button", { name: /반품률/ }).click();
  await expect(page.getByText(objects[0].ref, { exact: true })).toBeVisible();
  await expect(page.locator("dialog dialog")).toHaveCount(0);
  await expect(page.getByRole("list").getByText("분자 / 분모", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Recipe 만들기" }).click();
  await expect(page).toHaveURL(/\/recipes\/new\?method=analysis\.metric_lookup&metric=/);
  let checked: typeof recipe | undefined;
  await page.route("**/api/recipes:compile", route => {
    checked = route.request().postDataJSON().recipe;
    return route.fulfill({ json: { status: "valid", diagnostics: [], plan: { handoffs: [], steps: [] }, recipe: checked } });
  });
  await page.getByRole("button", { name: "실행 계획 확인" }).click();
  expect(checked?.semantic_scope.primary_metric).toBe(objects[0].ref);
  expect(checked?.steps[0]).toMatchObject({ method: "analysis.metric_lookup", bindings: { metric: "$scope.primary_metric" } });
});

test("the analysis library shows the active Recipe without stale work copies", async ({ page }) => {
  const draftRequests: string[] = [];
  page.on("request", request => {
    if (new URL(request.url()).pathname === "/api/recipes:drafts") draftRequests.push(request.url());
  });
  await page.route("**/api/recipes", route => route.fulfill({ json: [recipe] }));
  await page.route("**/api/recipes:drafts", route => route.fulfill({ json: [
    { ...recipe, version: "1.0.1", status: "draft", title: "이전 작업본" },
  ] }));
  await page.goto("/recipes");
  await expect(page.getByRole("link", { name: /매출 변화 정리/ })).toHaveCount(1);
  await expect(page.getByText("v1.0.0", { exact: true })).toBeVisible();
  await expect(page.getByText(/초안|이전 작업본/)).toHaveCount(0);
  expect(draftRequests).toEqual([]);
});

test("catalog permission errors explain the next step", async ({ page }) => {
  await page.route("**/api/semantic/catalog", (route) => route.fulfill({ status: 401, json: { error: { code: "UNAUTHENTICATED", message: "A Cube user token is required." } } }));
  await page.goto("/catalog");
  await expect(page.getByRole("heading", { name: "카탈로그에 연결할 수 없습니다" })).toBeVisible();
  await expect(page.getByText("연결 주소와 접근 권한을 확인한 다음 다시 시도해 주세요.")).toBeVisible();
  await page.getByRole("link", { name: "연결 설정 열기" }).click();
  await expect(page.getByRole("heading", { name: "시맨틱 레이어 연결" })).toBeVisible();
});

test("workspace token is used by the catalog and kept for this browser session", async ({ page }) => {
  await page.route("**/api/sources/current", route => route.fulfill({ json: { auth_method: "token" } }));
  const authHeaders: string[] = [];
  await page.route("**/api/semantic/catalog", async (route) => {
    authHeaders.push(route.request().headers().authorization ?? "");
    await route.fulfill({ json: { provider: "cube", instance: "local", objects, hierarchies: {}, discovered_at: new Date().toISOString() } });
  });
  await page.goto("/catalog");
  await page.getByRole("button", { name: /Access token required|접근 토큰 필요/ }).click();
  await page.getByLabel("사용자 접근 토큰").fill("cube-user-token");
  await page.getByRole("button", { name: "저장" }).click();
  await expect(page.getByRole("heading", { name: "Cube 카탈로그" })).toBeVisible();
  await expect.poll(() => authHeaders).toContain("Bearer cube-user-token");
  await page.reload();
  await expect(page.getByRole("button", { name: /Using a token|토큰 사용 중/ })).toBeVisible();
  await expect.poll(() => authHeaders.at(-1)).toBe("Bearer cube-user-token");
});

test("token-free local Cube does not ask for a user token", async ({ page }) => {
  await page.route("**/api/sources/current", route => route.fulfill({ json: { auth_method: "none" } }));
  await page.goto("/catalog");
  await expect(page.getByRole("button", { name: /Access token required|접근 토큰 필요/ })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "연결 설정", exact: true })).toBeVisible();
});

test("legacy design route returns to the product entry and mobile has no overflow", async ({ page }) => {
  await page.goto("/design");
  await expect(page).toHaveURL(/\/recipes$/);
  await expect(page.getByRole("heading", { name: /Recipes|분석 절차/ })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("open a Recipe in an Agent and inspect an already recorded Run", async ({ page }) => {
  await page.route("**/api/recipes/revenue-review", route => route.fulfill({ json: recipe }));
  await page.route("**/api/recipes/revenue-review/edit", route => route.fulfill({ json: recipe }));
  await page.route("**/api/recipes", route => route.fulfill({ json: [recipe] }));
  await page.route("**/api/me", route => route.fulfill({ json: { subject: "analyst" } }));
  const executionRequests: string[] = [];
  await page.route(/\/api\/(?:recipes:preview|recipes:confirm-preview|runs)$/, route => {
    if (route.request().method() !== "GET") executionRequests.push(route.request().url());
    return route.fulfill({ json: [] });
  });
  const run = {
    id: "journey-run", status: "completed", origin: "mcp", plan: { scope: {} }, recipe_snapshot: recipe, preview: true,
    caller: { subject: "analyst", groups: [] }, shared_with: [], created_at: new Date().toISOString(), validation: [],
    steps: [{ step: { id: "trend", method: "query.trend", bindings: { metric: objects[1].ref }, params: { granularity: "month" } },
      method: "method://query.trend@1.0.0", result: { status: "success", warnings: [], validation: [],
        primary: { type: "table", title: "매출 추이", data: [{ month: "2026-09", revenue: 140 }] }, artifacts: [],
        provenance: { method: "method://query.trend@1.0.0", semantic_refs: [objects[1].ref], queries: [{ native_query: "SELECT revenue", rows: 1, elapsed_ms: 4 }] } },
      started_at: new Date().toISOString(), finished_at: new Date().toISOString() }],
  };
  await page.route("**/api/runs/journey-run", route => route.fulfill({ json: run }));

  await page.goto("/recipes");
  await page.getByRole("textbox", { name: /Search analyses|분석 절차 검색/ }).fill("매출");
  await page.getByRole("link", { name: /매출 변화 정리/ }).click();
  await page.getByRole("button", { name: "실행", exact: true }).click();
  const launch = page.getByRole("dialog", { name: "실행", exact: true });
  await expect(launch.getByRole("button", { name: "Codex", exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Recipe 편집" }).click();
  await expect(page.getByRole("button", { name: "Recipe 전체 미리 실행" })).toHaveCount(0);
  await page.goto("/runs/journey-run");
  await expect(page).toHaveURL(/\/runs\/journey-run$/);
  await expect(page.locator("#run-step-detail").getByRole("heading", { name: "매출 추이" })).toBeVisible();
  await expect(page.getByRole("region", { name: "실행 그래프" })).toBeVisible();
  const evidence = page.getByRole("region", { name: "실행 쿼리 · SQL" });
  await expect(evidence).toBeVisible();
  await expect(evidence.getByText("SELECT revenue")).toBeHidden();
  await evidence.locator("summary").filter({ hasText: /쿼리 1/ }).click();
  await expect(evidence.getByRole("tab", { name: "시맨틱 레이어 요청", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(evidence.getByText("SELECT revenue")).toBeVisible();
  expect(executionRequests).toEqual([]);
});
