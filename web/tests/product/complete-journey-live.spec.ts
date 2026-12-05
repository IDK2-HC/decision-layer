import { expect, test } from "@playwright/test";

const runId = process.env.JOURNEY_RUN_ID;
test.skip(!runId, "Set JOURNEY_RUN_ID after the Complete Journey MCP test");

test("retail exploration shows peer benchmarks and opens a prefilled Recipe editor", async ({ page }, info) => {
  await page.goto(`/runs/${runId}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("364 매장");
  const graph = page.getByRole("region", { name: "실행 그래프" });
  await expect(graph.getByText("수취액이 가장 큰 상품 부문 확인")).toBeVisible();
  await expect(graph.getByText("364 매장의 식료품 쿠폰 사용 비율을 다른 매장과 비교")).toBeVisible();
  await expect(page.getByRole("img", { name: /그룹별 지표 값 그래프/ })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath("journey-run.png"), fullPage: true });
  const recipeGraph = page.getByRole("region", { name: "Recipe 그래프" });
  const candidateResponse = page.waitForResponse(response => new URL(response.url()).pathname.endsWith("/recipe-candidate"));
  await page.getByRole("link", { name: "이 Run으로 Recipe 만들기" }).click();
  const candidate = await candidateResponse;
  expect(candidate.ok()).toBe(true);
  const { recipe } = await candidate.json();
  const peerStep = recipe.steps.find((step: { method: string }) => step.method === "query.peer_comparison");
  expect(JSON.stringify(peerStep?.params.subject)).toContain("364");
  expect(JSON.stringify(peerStep?.params.peers)).toContain("GROCERY");
  await expect(recipeGraph).toBeVisible();
  await expect(page.getByRole("button", { name: "저장", exact: true })).toBeVisible();
  await recipeGraph.getByText("동료·전체 집단과 비교", { exact: true }).click();
  await expect(page.getByRole("textbox", { name: "이 단계에서 할 일", exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath("journey-candidate.png"), fullPage: true });
});
