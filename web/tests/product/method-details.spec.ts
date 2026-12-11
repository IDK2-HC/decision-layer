import type { Page } from "@playwright/test";
import { expect, test } from "../fixtures/offline-console";

const name = "example.weekly_comparison";
const prefix = new URL(process.env.PLAYWRIGHT_BASE_URL ?? "http://127.0.0.1:5210").pathname.replace(/\/$/, "");
const member = "cube://test/sales/net_revenue";
const guide = "---\nname: example.weekly_comparison\nversion: 1.0.0\n---\n# 주간 비교\n\n참조: `sales.net_revenue`, `unlisted.balance`, `net_kg`.\n";
const source = "def analyze(current, previous):\n    return []";
const roles = {
  product: { kind: "dimension", required: true, multiple: false, description: "", label: "상품" },
  revenue: { kind: "measure", required: true, multiple: false, description: "", label: "순매출" },
};
const manifest = {
  name, version: "1.0.0", kind: "stats", implementation: "python", description: "주간 지표를 비교합니다.",
  execution: "dataframe", roles, parameters: {}, outputs: ["table"],
  data_inputs: {
    current: { label: "이번 주", columns: roles, minimum_rows: 1, format: "dataframe", period_role: "current", time_granularity: "week" },
    previous: { label: "지난 주", columns: roles, minimum_rows: 1, format: "dataframe", period_role: "comparison", period_parameter: "previous_period" },
  },
  result_outputs: { strongest: { label: "변화가 가장 큰 상품", keys: { product: "상품" }, order: "큰 순서", columns: { change: null } } },
};

async function method(page: Page, overrides: Record<string, unknown> = {}, sourceOverrides: Record<string, unknown> = {}) {
  const m = { ...manifest, ...overrides };
  await page.route("**/api/tools", route => route.fulfill({ json: {
    tools: [{ name, title: "주간 상품 조사", implementation: m.implementation, version: m.version,
      manifest: m, permissions: {}, asset: null, status: "published" }], proposals: [], scopes: [],
  } }));
  await page.route(`**/api/methods/${name}/source`, route => route.fulfill({ json: {
    implementation: m.implementation, version: m.version, skill_markdown: guide,
    content: source, input_origin: "author_input_mapping", input_editable: false,
    permissions: { edit: false, publish: false }, history: [],
    code: { name, version: m.version, available: true, origin: "installed", files: [{ name: "method.py", content: source, sha256: "a".repeat(64) }] },
    ...sourceOverrides,
  } }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: {
    objects: [{ ref: member, title: "순매출", kind: "measure", data_type: "number", public: true }],
  } }));
  await page.goto(`${prefix}/methods/${name}`);
}

test("Python source opens first in a single tab row and Skill Markdown links exact visible Cube members", async ({ page }) => {
  const queryCalls: string[] = [];
  page.on("request", request => {
    if (/\/api\//.test(request.url()) && request.method() !== "GET") queryCalls.push(request.url());
  });
  await method(page);
  await expect(page.getByRole("tab", { name: "method.py", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tab", { name: "분석 지침", exact: true })).toHaveCount(0);
  await expect(page.getByLabel("이 분석의 작성 코드")).toContainText("def analyze");
  await page.getByRole("tab", { name: "SKILL.md", exact: true }).click();
  await expect(page.getByRole("tablist")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "원본 파일 보기" })).toHaveCount(0);
  await expect(page.getByText("Markdown 미리보기", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "주간 비교", exact: true })).toBeVisible();
  const cubeLinks = page.getByRole("link", { name: "sales.net_revenue", exact: true });
  await expect(cubeLinks).toHaveCount(1);
  await expect(cubeLinks).toHaveAttribute("title", "필드 정의 보기");
  const catalog = new URL(`../catalog?ref=${encodeURIComponent(member)}`, page.url());
  await expect(cubeLinks).toHaveAttribute("href", catalog.pathname + catalog.search);
  await expect(page.getByRole("link", { name: "unlisted.balance", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "입력 선택하고 테스트" })).toHaveCount(0);
  expect(queryCalls).toEqual([]);
});

test("I/O shows each table's scope, grain and handoffs from metadata", async ({ page }) => {
  await method(page);
  await page.getByRole("tab", { name: "입출력", exact: true }).click();
  await expect(page.getByText("입력 출처 · 작성자가 설정한 입력 테이블")).toBeVisible();
  const current = page.getByRole("region", { name: "current", exact: true });
  const previous = page.getByRole("region", { name: "previous", exact: true });
  await expect(current.getByRole("heading", { name: "이번 주 current" })).toBeVisible();
  await expect(current.getByRole("table").getByRole("rowheader", { name: /순매출.*revenue/ })).toBeVisible();
  await expect(current.getByText("선택한 그룹마다 한 행", { exact: true })).toBeVisible();
  await expect(previous.getByText("previous_period", { exact: true })).toBeVisible();
  await expect(page.getByText("변화가 가장 큰 상품", { exact: false })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByRole("tab", { name: "method.py", exact: true }).click();
  await expect(page.getByLabel("이 분석의 작성 코드")).toContainText("def analyze");
  await page.getByRole("tab", { name: "SKILL.md", exact: true }).click();
  await expect(page.getByRole("heading", { name: "주간 비교", exact: true })).toBeVisible();
});

test("automatic aggregate input explains the Recipe binding and localizes results", async ({ page }) => {
  const automatic = {
    value: { kind: "measure", required: true, label: "Value" },
    group: { kind: "dimension", required: false, label: "Group" },
  };
  await method(page, {
    input_origin: "plain_defaults", roles: automatic, outputs: ["table", "estimate"], result_outputs: {},
    data_inputs: { data: { columns: automatic, minimum_rows: 1, format: "dataframe", period_role: "current" } },
  });
  await page.getByRole("tab", { name: "입출력", exact: true }).click();
  const panel = page.getByRole("tabpanel");
  await expect(panel.getByText("기본 집계 입력 (자동 제공)", { exact: true })).toBeVisible();
  await expect(panel.getByText("Recipe 단계에서 연결한 지표와 기준 열이 자동으로 전달됩니다.", { exact: true })).toBeVisible();
  await expect(panel.getByText("data_inputs", { exact: false })).toHaveCount(0);
  await expect(panel.getByText("표 · 추정값", { exact: true })).toBeVisible();
  await expect(panel.getByRole("table")).toHaveCount(0);
});

test("advisory Skill opens the rendered document and copies the complete SKILL.md", async ({ page }) => {
  await method(page, { implementation: "skill", agent_executable: false, data_inputs: {}, roles: {}, outputs: [], result_outputs: {} },
    { content: guide, code: null, input_origin: "skill_frontmatter" });
  const skill = page.getByRole("tab", { name: "SKILL.md", exact: true });
  await expect(skill).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("heading", { name: "주간 비교", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "분석 절차 만들기" })).toHaveCount(0);
  await page.getByRole("tab", { name: "입출력", exact: true }).click();
  await expect(page.getByText("별도로 선언된 입력이 없습니다.")).toBeVisible();
  await skill.click();
  await page.evaluate(() => Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: async (value: string) => {
    sessionStorage.setItem("method-source-copy", value);
  } } }));
  await page.getByRole("button", { name: "SKILL.md 복사" }).click();
  await expect(page.getByRole("status")).toContainText("Markdown을 복사했습니다.");
  expect(await page.evaluate(() => sessionStorage.getItem("method-source-copy"))).toBe(guide);
});
