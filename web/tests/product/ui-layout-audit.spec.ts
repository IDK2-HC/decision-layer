import { test, expect } from "../fixtures/offline-console";
import { toolCatalogue } from "../fixtures/tool-catalogue";
import type { Page } from "@playwright/test";

const metric = "cube://poc/transactions/receipts";
const date = "cube://poc/transactions/date";
const sku = "cube://poc/transactions/product";
const objects = [
  { ref: metric, kind: "measure", data_type: "number", public: true, title: "거래 수취액", description: "선택한 기간에 발생한 거래의 수취액 합계", metric_kind: "additive" },
  { ref: date, kind: "time_dimension", data_type: "time", public: true, title: "거래일" },
  { ref: sku, kind: "dimension", data_type: "string", public: true, title: "제품코드" },
];
const skill = { name: "analysis.metric_lookup", version: "2.2.0", implementation: "skill", agent_executable: true, kind: "query", description: "지표와 기간을 선택해 조회합니다.", roles: {}, parameters: {}, outputs: ["table"], execution: "agent_guided" } as const;
const inputTable = {
  columns: { amount: { kind: "measure", data_type: "number", label: "거래 수취액", required: true, multiple: false, description: "" } },
  period_role: "current", format: "dataframe", minimum_rows: 1,
} as const;
const python = {
  name: "audit.weekly_change", version: "2.1.0", label: "주간 매출과 재고 변화 확인", implementation: "python",
  roles: {}, parameters: {}, outputs: ["table"], description: "평가 주와 직전 주의 판매량을 현재 재고에 맞춰 비교합니다.",
  data_inputs: { current: { ...inputTable, label: "평가 주 출고" }, previous: { ...inputTable, label: "직전 주 출고" }, inventory: { ...inputTable, label: "현재 재고" } },
} as const;
const pythonSource = "def analyze(current, previous, inventory):\n    return current.merge(previous, on='amount', how='left')\n";
const skillSource = "---\nname: analysis.metric_lookup\nversion: 2.2.0\n---\n## 거래 수취액 조회\n\n조회 기간을 정해 **거래 수취액**을 확인합니다.\n";
const pythonGuide = "---\nname: audit.weekly_change\nversion: 2.1.0\n---\n## 비교 절차\n\n평가 주와 직전 주를 비교합니다.\n";
const steps = [
  { id: "rank", method: python.name, method_version: python.version, bindings: { metric }, params: {}, purpose: "평가 주와 직전 주의 주간 순위를 비교합니다." },
  { id: "read", method: skill.name, method_version: skill.version, bindings: { metric }, params: {}, uses: ["rank"], purpose: "주간 순위에서 확인한 후보의 수취액을 봅니다." },
];
const handoffs = [{ from_step_id: "rank", to_step_id: "read", output: "제품 목록", target_input: "ranked_products", member: sku }];
const recipe = {
  name: "layout-audit", title: "기간별 거래 수취액 확인", version: "1.0.0", description: "주간 순위에서 후보를 고르고 거래 수취액을 확인합니다.",
  status: "published", authoring: "natural", mode: "pipeline", space: "sales",
  routing: { use_for: [], do_not_use_for: [] }, semantic_scope: { primary_metric: metric, related_metrics: [], preferred_dimensions: [], required_filters: [] },
  steps, allowed_methods: [], validators: [], limits: { max_steps: 12, max_queries: 30 },
  handoffs, compiled_plan: { fingerprint: "synthetic-audit", handoffs },
};
const veryLongSql = "SELECT sum(receipts) FROM transaction_data WHERE " + "transaction_date >= $1 AND ".repeat(40) + "transaction_date <= $2";
const result = {
  status: "success", primary: { type: "table", title: "조회 결과", data: [{ receipts: 42 }] }, artifacts: [], validation: [], warnings: [],
  provenance: { semantic_refs: [metric], queries: [
    { provider: "cube", instance: "poc", native_query: { measures: ["transactions.receipts"], _view: "transactions" }, compiled_sql: veryLongSql, rows: 1, elapsed_ms: 12 },
    { provider: "cube", instance: "poc", native_query: { dimensions: ["transactions.date"] }, compiled_sql: "SELECT transaction_date", rows: 2, elapsed_ms: 14 },
    { provider: "cube", instance: "poc", native_query: { dimensions: ["transactions.product"] }, compiled_sql: null, rows: 0, elapsed_ms: 8 },
  ] },
};
const run = {
  id: "layout-audit", origin: "mcp", status: "completed", created_at: "2026-11-03T00:00:00Z", title: "주간 거래 수취액 조회",
  plan: { question: "Decision Layer MCP로 전체 기간의 수취액 합계를 조회하고 Run 링크를 알려줘.", scope: { date_range: ["2000-01-01", "2000-12-31"], time_dimension: date }, recipe: "recipe://layout-audit@1.0.0" },
  recipe_snapshot: recipe, caller: { subject: "joe", groups: [] }, shared_with: [], validation: [],
  steps: [{ step: steps[0], result }, { step: steps[1], result, skill: {
    guide: { name: skill.name, version: skill.version, markdown: skillSource, sha256: "a".repeat(64), enforcement: "advisory", suggested_methods: [] },
    status: "completed", queries: [{ id: "read", purpose: "거래 수취액 확인", status: "success", started_at: "2026-11-03T00:00:00Z", spec: {}, result }],
  } }],
};
const source = { deployment_mode: "shared", provider: "cube", instance: "poc", api_url: "http://heartcube:4000/cubejs-api/v1", auth_method: "token", service_groups: [], environment_overrides: {}, editable: false, admin_configured: false, admin_required: true };
const caller = { subject: "joe", name: "joe", authentication: "login", role: "admin", space_roles: { sales: "manager" } };
const methods = [{ ...skill, outputs: [...skill.outputs], space: "sales" }, { ...python, outputs: [...python.outputs], space: "sales" }];
const routes: Record<string, unknown> = {
  "/sources/current": source,
  "/me": caller,
  "/me/permissions": { caller, spaces: [{ space_id: "sales", space_name: "영업", manage: true }] },
  "/project": { name: "customer_poc", path: "/project/customer_poc" },
  "/semantic/catalog": { provider: "cube", instance: "poc", objects, hierarchies: {} },
  "/sources/current/readiness": { metrics: [{ metric: objects[0], checks: { time: { status: "ready", dimensions: [date] }, decomposition: { status: "not_applicable" } } }] },
  "/tools": toolCatalogue(methods),
  "/methods": methods,
  "/methods:capabilities": { create: true },
  "/methods:drafts": [],
  ["/methods/" + skill.name]: skill,
  ["/methods/" + skill.name + "/source"]: { name: skill.name, version: skill.version, implementation: "skill", content: skillSource, history: [], space: "sales", permissions: { write: true } },
  ["/methods/" + python.name]: python,
  ["/methods/" + python.name + "/source"]: {
    name: python.name, version: python.version, implementation: "python", history: [], space: "sales", permissions: { write: true },
    input_origin: "compiled_registration", skill_markdown: pythonGuide, code: {
      available: true, version: python.version, authoring_content: pythonSource,
      files: [{ name: "method.py", content: pythonSource, sha256: "a".repeat(64) }, { name: "SKILL.md", content: pythonGuide, sha256: "b".repeat(64) }],
    },
  },
  "/recipes": [recipe],
  "/recipes/layout-audit": recipe,
  "/recipes/layout-audit/edit": recipe,
  "/recipes/layout-audit/runs": [run],
  "/recipes/layout-audit/history": [],
  "/recipes/layout-audit/reuse": {},
  "/recipes/layout-audit/model-status": { status: "current" },
  "/runs": [run],
  "/runs/layout-audit": run,
  "/spaces": [{ id: "sales", name: "영업", bindings: [{ group: "sales", role: "manager" }] }],
  "/admin/directory/status": { configured: true, platform_admin: true },
};

async function contained(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  const badControls = await page.locator("main button:visible, main input:visible, main select:visible").evaluateAll(elements => elements.filter(element => {
    const rect = element.getBoundingClientRect();
    return !element.closest(".react-flow") && (rect.left < -1 || rect.right > innerWidth + 1);
  }).map(element => element.getAttribute("aria-label") || element.textContent));
  expect(badControls).toEqual([]);
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("decision-layer.locale", "ko"));
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname.slice("/api".length);
    if (route.request().method() !== "GET") return route.fulfill({ status: 405, json: { error: { code: "AUDIT_READ_ONLY" } } });
    const data = routes[path];
    return data === undefined ? route.fulfill({ status: 404, json: { error: { code: "NOT_FOUND", message: "Audit fixture not found" } } }) : route.fulfill({ json: data });
  });
});

type AuditPage = { label: string; path: string; heading: string; verify?: (page: Page) => Promise<void> };
const pages: AuditPage[] = [
  { label: "Recipe list", path: "/recipes", heading: "분석 절차", verify: async page => { await expect(page.getByRole("link", { name: /기간별 거래 수취액 확인/ }).first()).toBeVisible(); } },
  { label: "Recipe detail", path: "/recipes/layout-audit", heading: recipe.title, verify: async page => {
    await expect(page.locator(".react-flow__node").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "실행", exact: true })).toBeVisible();
  } },
  { label: "Recipe editor", path: "/recipes/layout-audit/edit", heading: "분석 절차 편집", verify: async page => {
    await expect(page.locator(".react-flow__node").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "저장", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "발행 검토" })).toHaveCount(0);
    const flow = page.getByRole("region", { name: "분석 흐름", exact: true });
    if (page.viewportSize()!.width <= 1100) {
      const widthRatio = await flow.evaluate(element =>
        element.getBoundingClientRect().width / element.parentElement!.getBoundingClientRect().width);
      expect(widthRatio).toBeGreaterThan(0.9);
    }
  } },
  { label: "New Recipe editor", path: "/recipes/new", heading: "새 분석 절차" },
  { label: "Catalog", path: "/catalog", heading: "Cube 카탈로그", verify: async page => { await expect(page.getByRole("button", { name: /거래 수취액/ })).toBeVisible(); } },
  { label: "Catalog field", path: "/catalog?ref=" + encodeURIComponent(metric), heading: "Cube 카탈로그", verify: async page => { await expect(page.getByRole("region", { name: "필드 상세" }).getByText(metric, { exact: true })).toBeVisible(); } },
  { label: "Method list", path: "/methods", heading: "분석 도구", verify: async page => { await expect(page.getByRole("link", { name: /주간 매출과 재고 변화 확인/ })).toBeVisible(); } },
  { label: "Python source", path: "/methods/" + python.name, heading: python.label, verify: async page => {
    await expect(page.locator("main pre:visible").getByText(/def analyze/)).toBeVisible();
    await expect(page.getByRole("button", { name: "원본 파일 보기" })).toHaveCount(0);
    await page.getByRole("tab", { name: "SKILL.md", exact: true }).click();
    await expect(page.getByRole("heading", { name: "비교 절차" })).toBeVisible();
    await expect(page.getByRole("button", { name: "SKILL.md 복사" })).toHaveCount(1);
    await expect(page.getByRole("button", { name: "Markdown 미리보기" })).toHaveCount(0);
    await page.getByRole("tab", { name: "method.py", exact: true }).click();
  } },
  { label: "Python input and output", path: "/methods/" + python.name, heading: python.label, verify: async page => {
    await page.getByRole("tab", { name: "입출력", exact: true }).click();
    for (const name of ["평가 주 출고", "직전 주 출고", "현재 재고"]) {
      await expect(page.getByRole("heading", { name: new RegExp(name) })).toBeVisible();
    }
    await expect(page.getByRole("table")).toHaveCount(3);
  } },
  { label: "Method Agent handoff", path: "/methods/" + python.name, heading: python.label, verify: async page => {
    await page.getByRole("button", { name: "AI에서 수정", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "AI에서 수정" });
    await expect(dialog.getByRole("button", { name: "요청 복사", exact: true })).toBeVisible();
  } },
  { label: "Skill source", path: "/methods/" + skill.name, heading: "지표 조회", verify: async page => {
    await expect(page.getByRole("heading", { name: "거래 수취액 조회" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "method.py", exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "SKILL.md 복사" })).toHaveCount(1);
  } },
  { label: "New Method", path: "/methods/new", heading: "새 Method" },
  { label: "Run list", path: "/runs", heading: "분석 기록", verify: async page => {
    const row = page.getByRole("link", { name: new RegExp(run.title) });
    await expect(row).toBeVisible();
    if (page.viewportSize()!.width <= 1000) {
      const fraction = await row.evaluate(element => element.querySelector("strong")!.getBoundingClientRect().width / element.getBoundingClientRect().width);
      expect(fraction).toBeGreaterThan(0.7);
    }
  } },
  { label: "Run detail", path: "/runs/layout-audit", heading: run.title, verify: async page => { await expect(page.getByRole("region", { name: "실행 쿼리 · SQL" })).toBeVisible(); } },
  { label: "Source settings", path: "/sources", heading: "시맨틱 레이어 연결" },
  { label: "Team access", path: "/access", heading: "팀 및 권한" },
];

for (const { label, path, heading, verify } of pages) {
  test("layout keeps controls usable on " + label, async ({ page }, info) => {
    const errors: string[] = [];
    const mutations: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("request", request => {
      if (new URL(request.url()).pathname.startsWith("/api/") && request.method() !== "GET") mutations.push(request.method() + " " + request.url());
    });
    await page.goto(path);
    await expect(page.getByRole("heading", { name: heading, exact: true, level: 1 })).toBeVisible();
    await expect(page.getByLabel("joe 계정으로 로그인됨")).toBeVisible();
    await verify?.(page);
    await contained(page);
    expect(mutations).toEqual([]);
    expect(errors).toEqual([]);
    await page.screenshot({ path: info.outputPath("layout.png"), fullPage: true });
  });
}

test("query and SQL headings share padded alignment and code scrolls locally", async ({ page }, info) => {
  await page.goto("/runs/layout-audit");
  const evidence = page.getByRole("region", { name: "실행 쿼리 · SQL" });
  const rows = evidence.locator('details[class*="flatRow"]');
  const requestTab = evidence.getByRole("tab", { name: "Cube 요청 (JSON)", exact: true });
  const sqlTab = evidence.getByRole("tab", { name: "컴파일 SQL", exact: true });
  const request = evidence.getByLabel("쿼리 1 원본 요청", { exact: true });
  const sql = evidence.getByLabel("컴파일 SQL 1", { exact: true });
  await expect(rows).toHaveCount(3);
  await expect(rows.locator("summary")).toHaveText([/쿼리 1 · cube · poc/, /쿼리 2 · cube · poc/, /쿼리 3 · cube · poc/]);
  await expect(evidence.locator("details[open], pre:visible")).toHaveCount(0);
  await expect(request).toBeHidden();
  await expect(sql).toBeHidden();
  await rows.first().locator("summary").click();
  await expect(evidence.locator("details[open]")).toHaveCount(1);
  await expect(evidence.locator("details details")).toHaveCount(0);
  await expect(evidence.locator('section[class*="queryCard"], section > header')).toHaveCount(0);
  await expect(rows.first()).toHaveCSS("border-top-width", "0px");
  await expect(requestTab).toHaveAttribute("aria-selected", "true");
  await expect(request).toBeVisible();
  await expect(sql).toBeHidden();
  await sqlTab.click();
  await expect(sqlTab).toHaveAttribute("aria-selected", "true");
  await expect(sql).toBeVisible();
  await expect(request).toBeHidden();
  await expect(evidence.locator("pre:visible")).toHaveCount(1);
  for (const [key, selected] of [["Home", requestTab], ["End", sqlTab], ["ArrowRight", requestTab], ["ArrowLeft", sqlTab]] as const) {
    await page.keyboard.press(key);
    await expect(selected).toBeFocused();
    await expect(selected).toHaveAttribute("aria-selected", "true");
  }
  const geometry = await sql.evaluate(element => {
    const row = element.closest("details")!;
    const tabs = row.querySelector('[role="tablist"]')!.getBoundingClientRect();
    const code = element.getBoundingClientRect();
    const panel = element.parentElement!.getBoundingClientRect();
    return {
      inset: tabs.left - row.getBoundingClientRect().left, alignment: Math.abs(tabs.left - code.left),
      contained: code.right <= panel.right, height: code.height, scrolls: element.scrollWidth > element.clientWidth,
    };
  });
  expect(geometry.inset).toBeGreaterThanOrEqual(16);
  expect(geometry.alignment).toBeLessThan(1);
  expect(geometry.contained).toBe(true);
  expect(geometry.height).toBeLessThanOrEqual(280);
  expect(geometry.scrolls).toBe(true);
  await contained(page);
  await page.screenshot({ path: info.outputPath("query-evidence-insets.png"), fullPage: true });

  await rows.first().locator("summary").click();
  await rows.last().locator("summary").click();
  await sqlTab.click();
  await expect(evidence.getByRole("button", { name: "SQL 3 복사" })).toBeDisabled();
  await expect(evidence.getByRole("tabpanel")).toContainText(/SQL/);
  await expect(evidence.locator("pre:visible")).toHaveCount(0);
});

test("query copy reports success and SQL copy failures provide recovery", async ({ page }) => {
  await page.goto("/runs/layout-audit");
  const evidence = page.getByRole("region", { name: "실행 쿼리 · SQL" });
  await evidence.locator("summary").filter({ hasText: /쿼리 1/ }).click();
  await page.evaluate(() => Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: async (text: string) => {
      const request = JSON.parse(text);
      if ("_view" in request || request.measures?.[0] !== "transactions.receipts") throw new Error("Wrong request copied");
    } },
  }));
  await page.getByRole("button", { name: "쿼리 1 복사" }).click();
  await expect(evidence.getByRole("status")).toHaveText("복사했습니다");
  await evidence.getByRole("tab", { name: "컴파일 SQL", exact: true }).click();
  await expect(evidence.getByRole("status")).toHaveCount(0);
  await page.evaluate(() => Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async () => { throw new Error("Clipboard unavailable"); } } }));
  await page.getByRole("button", { name: "SQL 1 복사" }).click();
  await expect(evidence.getByRole("alert")).toContainText("복사하지 못했습니다");
  await expect(evidence.getByLabel("컴파일 SQL 1", { exact: true })).toHaveText(veryLongSql);
  await page.evaluate(expected => Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: async (text: string) => { if (text !== expected) throw new Error("Wrong SQL copied"); } },
  }), veryLongSql);
  await page.getByRole("button", { name: "SQL 1 복사" }).click();
  await expect(evidence.getByRole("status")).toHaveText("복사했습니다");
});

test("long account and project names do not displace navigation or dialog close", async ({ page }) => {
  const name = "verylongidentity".repeat(12);
  await page.route("**/api/me", route => route.fulfill({ json: { subject: "joe", name, role: "admin", authentication: "login" } }));
  await page.route("**/api/project", route => route.fulfill({ json: { name, path: "/project/" + name } }));
  await page.goto("/sources");
  await expect(page.getByLabel(`${name} 계정으로 로그인됨`)).toBeVisible();
  await expect(page.getByLabel(`프로젝트 ${name}`)).toBeVisible();
  await contained(page);
  const widths = await page.locator(".app-topbar").evaluate(header => [...header.children].filter(child => child.getBoundingClientRect().width > 0).map(child => ({ left: child.getBoundingClientRect().left, right: child.getBoundingClientRect().right })));
  expect(widths.every((box, i) => i === 0 || box.left >= widths[i - 1].right - 1)).toBe(true);
});

test("compact catalog opens the exact field's inline detail", async ({ page }) => {
  await page.goto("/catalog");
  const trigger = page.getByRole("button", { name: /거래 수취액/ });
  await trigger.click();
  const detail = page.getByRole("region", { name: "필드 상세" });
  await expect(detail).toBeVisible();
  await expect(detail.getByText(metric, { exact: true })).toBeVisible();
  await expect(detail.getByRole("link", { name: "Recipe 만들기", exact: true })).toBeVisible();
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  await page.getByLabel("필드 검색").fill("없는지표");
  await expect(page.getByText("필드 0개", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "검색 초기화" })).toBeVisible();
  await contained(page);
});

test("Recipe list navigation arrows are right aligned", async ({ page }) => {
  await page.goto("/recipes");
  const row = page.getByRole("link", { name: new RegExp(recipe.description) });
  await expect(row).toBeVisible();
  const geometry = await row.evaluate(element => {
    const row = element.getBoundingClientRect();
    const arrow = element.querySelector("svg")!.getBoundingClientRect();
    return { rightInset: row.right - arrow.right, centerOffset: Math.abs(arrow.y + arrow.height / 2 - row.y - row.height / 2) };
  });
  expect(geometry.rightInset).toBeGreaterThanOrEqual(8);
  expect(geometry.rightInset).toBeLessThanOrEqual(24);
  expect(geometry.centerOffset).toBeLessThan(1);
  await row.click();
  await expect(page).toHaveURL(/recipes\/layout-audit$/);
});

test("flow controls fit under the graph and can change its zoom", async ({ page }) => {
  await page.route("**/api/runs/layout-audit", route => route.fulfill({
    json: { ...run, steps: [run.steps[0], { ...run.steps[0], step: { ...run.steps[0].step, id: "compare" } }] },
  }));
  await page.goto("/runs/layout-audit");
  const graph = page.getByRole("region", { name: "실행 그래프" });
  const toolbar = graph.getByRole("group", { name: "흐름도 탐색" });
  await expect(toolbar).toBeVisible();
  const geometry = await toolbar.evaluate(element => {
    const controls = element.getBoundingClientRect();
    const diagram = element.previousElementSibling!.getBoundingClientRect();
    return {
      underDiagram: controls.top >= diagram.bottom - 1,
      allFit: [...element.querySelectorAll("button")].every(button => {
        const rect = button.getBoundingClientRect();
        return rect.left >= controls.left && rect.right <= controls.right && rect.width > 0;
      }),
    };
  });
  expect(geometry).toEqual({ underDiagram: true, allFit: true });
  const viewport = graph.locator(".react-flow__viewport");
  await expect(viewport).toBeVisible();
  const previousTransform = await viewport.evaluate(element => getComputedStyle(element).transform);
  await toolbar.getByRole("button", { name: "축소" }).click();
  await expect.poll(() => viewport.evaluate(element => getComputedStyle(element).transform)).not.toBe(previousTransform);
  await toolbar.getByRole("button", { name: "전체 보기" }).click();
  const canvas = page.locator('#run-analysis-path [class*="viewport"][data-flush]');
  await expect(canvas).toHaveCSS("border-top-width", "0px");
  await expect(canvas).toHaveCSS("border-radius", "0px");

  await page.goto("/recipes/layout-audit/edit");
  const editorCanvas = page.locator('[class*="flow-graph"][class*="viewport"]');
  await expect(editorCanvas).toHaveCSS("border-top-width", "1px");
  await expect(editorCanvas).toHaveCSS("border-radius", "12px");
});
