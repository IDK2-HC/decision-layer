import { expect, test } from "../fixtures/offline-console";
import { toolCatalogue } from "../fixtures/tool-catalogue";

const base = { version: "1.0.0", kind: "query", roles: {}, parameters: {}, outputs: ["table"], description: "선택한 데이터로 분석합니다." } as const;
const skill = { ...base, name: "analysis.metric_lookup", implementation: "skill", agent_executable: true, outputs: ["table"] } as const;
const python = { ...base, name: "stats.regression_adjustment", implementation: "python", outputs: ["table"] } as const;
const catalogue = () => toolCatalogue([{ ...skill, outputs: [...skill.outputs] }, { ...python, outputs: [...python.outputs] }]);

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("decision-layer.locale", "ko"));
  await page.route("**/api/tools", route => route.fulfill({ json: catalogue() }));
  await page.route("**/api/methods:drafts", route => route.fulfill({ json: [] }));
  await page.route("**/api/runs?limit=100", route => route.fulfill({ json: [] }));
});

test("methods distinguish guidance and calculations and support search", async ({ page }, info) => {
  await page.goto("/methods");
  const skillRow = page.getByRole("link", { name: /지표 조회.*분석 지침/ });
  const pythonRow = page.getByRole("link", { name: /OLS 회귀분석.*Python 함수/ });
  await expect(skillRow).toBeVisible();
  await expect(pythonRow).toBeVisible();
  const search = page.getByRole("textbox", { name: "분석 방법 검색" });
  await search.fill("regression");
  await expect(skillRow).toHaveCount(0);
  await expect(pythonRow).toBeVisible();
  await search.clear();
  await expect(skillRow).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath("methods.png"), fullPage: true });
});

test("failed loading is not an empty successful library and retry recovers", async ({ page }) => {
  let fail = true;
  await page.route("**/api/tools", route => fail ? route.abort() : route.fulfill({ json: catalogue() }));
  await page.goto("/methods");
  await expect(page.getByRole("alert").filter({ hasText: "분석 방법을 불러오지 못했습니다" })).toBeVisible();
  await expect(page.getByText("등록된 분석 방법이 없습니다")).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "분석 방법 검색" })).toHaveCount(0);
  fail = false;
  await page.getByRole("button", { name: "다시 시도" }).click();
  await expect(page.getByRole("link", { name: /지표 조회/ })).toBeVisible();
});

test("version history links only to Runs recorded with that Method version", async ({ page }) => {
  await page.route(`**/api/methods/${python.name}/source`, route => route.fulfill({ json: {
    version: "1.0.0", implementation: "python", permissions: { write: false }, code: null, history: [],
  } }));
  const run = (id: string, version: string, status: string) => ({
    id, title: id, plan: { question: id }, steps: [{ method: `method://${python.name.replaceAll(".", "/")}@${version}`, started_at: "2026-02-01T00:00:00Z",
      result: { status, validation: [], provenance: { queries: [] } } }],
  });
  await page.route("**/api/runs?limit=100", route => route.fulfill({ json: [run("older-success", "0.9.0", "success"), run("current-refused", "1.0.0", "refused")] }));
  await page.goto(`/methods/${python.name}`);
  await page.getByRole("tab", { name: "버전·이력", exact: true }).click();
  const evidence = page.getByRole("region", { name: "이 버전의 분석 기록" });
  await expect(evidence).toContainText("검사로 중단");
  await expect(evidence.getByRole("link", { name: /current-refused/ })).toHaveAttribute("href", /\/runs\/current-refused$/);
  await expect(evidence.getByRole("link", { name: /older-success/ })).toHaveCount(0);
});
