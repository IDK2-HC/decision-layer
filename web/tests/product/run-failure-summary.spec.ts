import { expect, test } from "../fixtures/offline-console";

const cube = "Cube error: The query limit has been exceeded.";
const ref = "cube://test/sales/product_part";
const method = "qa.rows";
const stamp = "2026-12-08T12:26:00Z";
const question = [
  "Use `sample-group-comparison` to compare groups. " + "Review the recorded evidence for both groups. ".repeat(5),
  "- Period: 2026-02-02 \\~ 2026-02-08 (`sales.order_date`).",
  "- Filter: 가전, 생활용품.",
  "- Report the Run and recorded SQL.",
].join("\n");
const result = { status: "failed", primary: null, artifacts: [], validation: [], warnings: [cube], provenance: { queries: [], semantic_refs: [ref] } };
const step = { method, step: { id: "step_1", method, method_version: "0.1.0", purpose: "Compare groups", params: {}, bindings: {} },
  started_at: stamp, finished_at: stamp, result };
const run = { id: "failure-summary", origin: "mcp", created_at: stamp, status: "failed", error: null,
  caller: { subject: "alice", groups: [] }, shared_with: [], validation: [], steps: [step], query_attempts: [{ status: "failed" }],
  plan: { question, recipe: "recipe://sample-group-comparison@0.1.0",
    scope: { date_range: ["2026-02-02", "2026-02-08"], filters: [{ member: ref, operator: "equals", values: ["가전", "생활용품"] }] } },
  recipe_snapshot: { name: "sample-group-comparison", title: "주간 상품군 집계", version: "0.1.0", mode: "pipeline", steps: [step.step] },
  scope_resolution: { source: "caller" },
};

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem("decision-layer.locale", "ko");
    Object.defineProperty(navigator, "clipboard", {
      configurable: true, value: { writeText: async (value: string) => sessionStorage.setItem("copied", value) },
    });
  });
  await page.route("**/api/me", route => route.fulfill({ json: { subject: "alice" } }));
  await page.route("**/api/methods", route => route.fulfill({ json: [] }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [{ ref, title: "품목 구분", kind: "dimension" }], hierarchies: {} } }));
});

test("failed step appears in the Run summary with a safe question and compact path", async ({ page }) => {
  await page.route("**/api/runs/failure-summary", route => route.fulfill({ json: run }));
  await page.goto("/runs/failure-summary");
  const alert = page.getByRole("alert", { name: "단계 1에서 실행이 실패했습니다" });
  await expect(alert).toContainText(cube);
  await expect(alert).toContainText("단계 1에서 실행이 실패했습니다");
  const header = page.getByLabel("질문과 실행 정보");
  for (const text of ["실패", "2026-12-08 21:26 KST", "2026-02-02 ~ 2026-02-08", "v0.1.0", "가전, 생활용품", "조회 시도 1회"]) {
    await expect(header).toContainText(text);
  }
  const original = page.getByRole("region", { name: "질문 원문" });
  await expect(original.locator("code").filter({ hasText: "sales.order_date" })).toBeVisible();
  await expect(original.locator("li")).toHaveCount(3);
  await expect(original).not.toContainText("\\~");
  await original.getByRole("button", { name: "복사", exact: true }).click();
  expect(await page.evaluate(() => sessionStorage.getItem("copied"))).toBe(question);
  await original.getByRole("button", { name: "접기" }).click();
  await expect(original.getByRole("button", { name: "전체 보기" })).toHaveAttribute("aria-expanded", "false");
  await original.getByRole("button", { name: "전체 보기" }).click();
  const path = page.getByRole("region", { name: "실행 그래프" });
  const detail = page.locator("#run-step-detail");
  const coordinates = await Promise.all([alert, original, path, detail].map(region => region.boundingBox()));
  expect(coordinates.map(box => box!.y)).toEqual(coordinates.map(box => box!.y).sort((a, b) => a - b));
  expect((await path.boundingBox())!.height).toBeLessThan(160);
  await expect(path.locator(".react-flow")).toHaveCount(0);
  await alert.getByRole("button", { name: "실패한 단계 보기" }).click();
  await expect(detail).toBeFocused();
  await expect(detail).toContainText("SQL 생성/실행 전 Cube 요청 단계에서 실패하여 기록된 SQL이 없습니다.");
  for (const name of ["결과 요약", "실행 쿼리 · SQL"]) await expect(page.getByRole("region", { name })).toHaveCount(0);
  const evidence = page.getByRole("region", { name: "검증 · 근거" });
  await expect(evidence.getByRole("tab", { name: "사용한 설정" })).toBeVisible();
  await expect(evidence.getByRole("tab", { name: "출처" })).toBeVisible();
  for (const width of [320, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
});

test("a recorded Run error shows its code and completed runs disclose query evidence on demand", async ({ page }) => {
  let item: unknown = { ...run, summary: "Stored legacy conclusion", error: { code: "CUBE_PROVIDER_ERROR", message: "Recorded Run error" } };
  await page.route("**/api/runs/failure-summary", route => route.fulfill({ json: item }));
  await page.goto("/runs/failure-summary");
  await expect(page.getByRole("alert", { name: "분석 실행이 실패했습니다" })).toContainText("CUBE_PROVIDER_ERROR");
  const answer = page.getByRole("region", { name: "분석 답변" });
  await expect(answer.getByText(/구조화된 결론/)).toHaveCount(0);
  await answer.getByRole("button", { name: "기존 결론 원문 보기" }).click();
  await expect(page.getByRole("dialog", { name: "기존 결론 원문" })).toContainText("Stored legacy conclusion");
  await page.keyboard.press("Escape");
  const success = { ...result, status: "success", warnings: [], primary: { type: "table", title: "Count", data: [{ value: 2 }] },
    provenance: { semantic_refs: [ref], queries: [{ provider: "cube", instance: "test", native_query: { measures: ["sales.count"] }, compiled_sql: "SELECT 2", rows: 1, elapsed_ms: 2 }] } };
  item = { ...run, status: "completed", steps: [step, { ...step, step: { ...step.step, id: "step_2" }, result: success }] };
  await page.reload();
  await expect(page.getByLabel("질문과 실행 정보").getByRole("alert")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "결과 요약" })).toBeVisible();
  const queries = page.getByRole("region", { name: "실행 쿼리 · SQL" });
  const query = queries.locator("summary").filter({ hasText: /쿼리 1/ });
  await expect(query).toBeVisible();
  await expect(queries.getByText("SELECT 2")).toBeHidden();
  await expect(queries.getByLabel("쿼리 1 원본 요청")).toBeHidden();
  await query.click();
  await expect(queries.getByRole("tab", { name: "Cube 요청 (JSON)" })).toHaveAttribute("aria-selected", "true");
  await expect(queries.getByLabel("쿼리 1 원본 요청")).toBeVisible();
  await queries.getByRole("tab", { name: "컴파일 SQL", exact: true }).click();
  await expect(queries.getByText("SELECT 2")).toBeVisible();
  await expect(queries.getByRole("button", { name: "SQL 1 복사" })).toBeVisible();
  await expect(queries.getByLabel("쿼리 1 원본 요청")).toBeHidden();
  await expect(page.locator(".react-flow")).toBeVisible();
  expect((await page.locator(".react-flow").boundingBox())!.height).toBeLessThan(570);
});
