import type { Page } from "@playwright/test";
import { expect, test } from "../fixtures/offline-console";

// Run the same checks against Next or the console bundled in the Python wheel.
const prefix = (process.env.PLAYWRIGHT_UI_PREFIX ?? process.env.DL_TEST_UI_PREFIX
  ?? new URL(process.env.PLAYWRIGHT_BASE_URL ?? "http://127.0.0.1:5210").pathname).replace(/\/$/, "");
const stamp = "2026-02-01T00:00:00Z";
const metric = { ref: "cube://shop/customers/revenue", kind: "measure", title: "Revenue", data_type: "number", public: true };
const python = { name: "stats.regression_adjustment", version: "2.0.0", kind: "stats", implementation: "python", execution: "dataframe",  description: "Analyze observed relationships.",
  roles: {}, parameters: {}, outputs: ["estimate"], data_inputs: { data: { measures: ["outcome"], dimensions: [], entity: "entity_id", columns: {}, column_args: ["outcome"], format: "dataframe", minimum_rows: 10, period_role: "current" } } };
const skill = { ...python, name: "analysis.drilldown", implementation: "skill", agent_executable: true, data_inputs: {} };
const guide = { name: skill.name, version: "2.0.0", sha256: "a".repeat(64), enforcement: "advisory", markdown: "# Review groups\nQuery the governed metric.", suggested_methods: [] };
const source = "def analyze(data):\n    return data\n";
const methods = [skill, python];
const tools = methods.map(method => ({
  name: method.name, title: method.name, version: method.version,
  implementation: method.implementation, manifest: method,
}));
const skillMarkdown = `---\nname: ${python.name}\nversion: ${python.version}\n---\n# Read the regression result\n`;
const pythonSource = {
  implementation: "python", version: python.version, content: source, skill_markdown: skillMarkdown,
  code: { available: true, version: python.version, origin: "managed", authoring_content: source,
    files: [{ name: "method.py", content: source, sha256: "a".repeat(64) }] },
  permissions: { write: true }, history: [], space: "analysis",
};


async function setup(page: Page) {
  await page.addInitScript(() => localStorage.setItem("decision-layer.locale", "en"));
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname.replace(/^.*\/api/, "");
    const payload = path === "/tools" ? { tools, scopes: [] }
      : path === "/methods" ? methods
      : path === `/methods/${python.name}` ? python
      : path === `/methods/${skill.name}` ? skill
      : path.endsWith("/guide") ? guide
      : path === `/methods/${python.name}/source` ? pythonSource
      : path === "/me" ? { subject: "alice" }
      : path === "/project" ? { name: "my_team", path: "/projects/my_team" }
      : path === "/sources/current" ? { provider: "cube", instance: "shop", api_url: "http://localhost:4000", auth_method: "none", service_groups: [], editable: true, environment_overrides: {} }
      : path === "/semantic/catalog" ? { objects: [metric], hierarchies: {} }
      : path === "/sources/current/readiness" ? { metrics: [] }
      : [];
    return route.fulfill({ json: payload });
  });
}
async function language(page: Page, locale: string) {
  await page.getByRole("combobox", { name: "language", exact: true }).selectOption(locale);
  await expect(page.locator("html")).toHaveAttribute("lang", locale);
}
async function noKoreanUI(page: Page) {
  await expect(page.locator("main")).not.toContainText(/[가-힣]/);
}

test("language switching updates libraries, catalog, project navigation and API headers", async ({ page }) => {
  await setup(page);
  await page.goto(`${prefix}/methods`);
  await expect(page.getByRole("heading", { name: "Methods", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: /OLS regression/ })).toContainText("OLS regression");
  await page.getByRole("textbox", { name: "Search Methods", exact: true }).fill("OLS regression");
  const reloaded = page.waitForRequest(request => request.url().endsWith("/api/tools") && request.headers()["accept-language"] === "ko");
  await language(page, "ko");
  await reloaded;
  // Search includes localized fallback labels and is recomputed on locale changes.
  await expect(page.getByRole("link", { name: /OLS 회귀분석/ })).toHaveCount(0);
  await page.getByRole("textbox", { name: "분석 방법 검색", exact: true }).fill("");
  await expect(page.getByRole("link", { name: /OLS 회귀분석/ })).toContainText("OLS 회귀분석");
  await language(page, "en");
  await noKoreanUI(page);
  const project = page.locator(".app-project summary");
  if (await project.count()) {
    await project.click();
    await expect(page.getByText("Current project", { exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
  }
  for (const [path, english, korean] of [
    ["/recipes", "Recipes", "분석 절차"], ["/runs", "Runs", "분석 기록"],
    ["/catalog", "Cube catalog", "Cube 카탈로그"], ["/sources", "Semantic layer connection", "시맨틱 레이어 연결"],
  ]) {
    await page.goto(`${prefix}${path}`);
    await expect(page.getByRole("heading", { name: english, exact: true }).first()).toBeVisible();
    await noKoreanUI(page);
    await language(page, "ko");
    await expect(page.getByRole("heading", { name: korean, exact: true }).first()).toBeVisible();
    await language(page, "en");
    await noKoreanUI(page);
  }
});

test("Method source, inputs and AI handoff localize without changing source or prompt context", async ({ page }) => {
  await setup(page);
  const writes: string[] = [];
  page.on("request", request => {
    if (request.url().includes("/api/") && request.method() !== "GET") writes.push(request.url());
  });

  await page.goto(`${prefix}/methods/${python.name}`);
  await expect(page.getByRole("tab", { name: "method.py", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByLabel("Authorable analysis code", { exact: true })).toContainText("def analyze(data)");
  const edit = page.getByRole("button", { name: "Edit in AI", exact: true });
  await edit.click();
  const codex = page.getByRole("link", { name: "Open in Codex", exact: true });
  const prompt = new URL((await codex.getAttribute("href"))!).searchParams.get("prompt");
  expect(prompt).toContain(`${python.name}@${python.version}`);
  expect(prompt).toContain(`${new URL(page.url()).origin}/mcp`);
  expect(prompt).not.toContain(source);

  await page.keyboard.press("Escape");
  await expect(edit).toBeFocused();
  await page.getByRole("tab", { name: "SKILL.md", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Read the regression result", exact: true })).toBeVisible();
  await language(page, "ko");
  await expect(page.getByRole("tab", { name: "SKILL.md", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("heading", { name: "Read the regression result", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "AI에서 수정", exact: true }).click();
  const koreanCodex = page.getByRole("link", { name: "Codex에서 열기", exact: true });
  const koreanPrompt = new URL((await koreanCodex.getAttribute("href"))!).searchParams.get("prompt");
  expect(koreanPrompt).toContain(`${python.name}@${python.version}`);
  expect(koreanPrompt).toContain(`${new URL(page.url()).origin}/mcp`);
  expect(koreanPrompt).not.toContain(source);

  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "입출력", exact: true }).click();
  const inputs = page.getByRole("region", { name: "data", exact: true });
  await expect(inputs).toContainText("최소 10행");
  await language(page, "en");
  await expect(page.getByRole("tab", { name: "Method input and output", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(inputs).toContainText("Minimum 10 rows.");
  await expect(edit).toBeVisible();
  await noKoreanUI(page);
  expect(writes).toEqual([]);
});

test("Skill query inspection localizes statuses and dialogs while retaining recorded evidence", async ({ page }) => {
  await setup(page);
  const result = { status: "needs_input", primary: null, artifacts: [], warnings: [], validation: [], provenance: { method: "method://analysis/drilldown@2.0.0", semantic_refs: [], queries: [] } };
  await page.route("**/api/runs/locale-run", route => route.fulfill({ json: {
    id: "locale-run", origin: "mcp", status: "open", created_at: stamp, caller: { subject: "alice", groups: [] }, shared_with: [], validation: [],
    plan: { question: "Inspect revenue groups", scope: {} }, steps: [{ step: { id: "groups", method: skill.name, bindings: {}, params: {} }, method: result.provenance.method, started_at: stamp, result,
      skill: { guide, status: "refused", queries: [{ id: "wrong-period", purpose: "Inspect the rejected query", status: "failed", started_at: stamp, spec: { marker: "recorded-evidence" }, error: { code: "INVALID_BINDING", message: "Query dates do not match the Run." } }] } }],
  } }));
  await page.goto(`${prefix}/runs/locale-run`);
  await page.getByRole("button", { name: "Inspect failed queries", exact: true }).click();
  await expect(page.getByRole("region", { name: "Query details" })).toContainText("Query failed");
  await page.getByRole("button", { name: "Original request", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Original query request" })).toContainText("recorded-evidence");
  await page.keyboard.press("Escape");
  await language(page, "ko");
  await expect(page.getByRole("region", { name: "조회 상세" })).toContainText("조회 실패");
  await page.getByRole("button", { name: "요청 원문", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "조회 요청 원문" })).toContainText("recorded-evidence");
});
