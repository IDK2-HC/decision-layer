import { expect, test } from "../fixtures/offline-console";
import type { SemanticObject } from "../../lib/api";
import { suggestedDateRange, suggestedTimeDimension } from "../../lib/semantic-dates";

const metric = "cube://production/manufacturing/defects";
const time = "cube://production/manufacturing/inspection_date";
const object: SemanticObject = { ref: time, kind: "time_dimension", title: "검사일", data_type: "time", public: true,
  metadata: { suggestedDateRange: ["2023-01-01", "2023-09-30"] } };
const measure: SemanticObject = { ref: metric, kind: "measure", title: "Defects", data_type: "number", public: true,
  dimension_refs: [time], time_dimension: time };
const baseRecipe = { authoring: "natural", name: "defect-review", version: "1.0.0", description: "품질 검사 분석", mode: "pipeline",
  routing: { use_for: [], do_not_use_for: [] },
  semantic_scope: { primary_metric: metric, related_metrics: [], preferred_dimensions: [], required_filters: [] },
  steps: [{ id: "trend", method: "query.trend", bindings: { metric }, params: {} }],
  allowed_methods: [], validators: [], limits: { max_steps: 12, max_queries: 30 } };

test("period hints follow provider declarations instead of reference paths", () => {
  expect(suggestedDateRange(object)).toEqual(["2023-01-01", "2023-09-30"]);
  for (const range of [["2023-02-29", "2023-09-30"], ["2024-01-01", "2023-01-01"], [1, 2]])
    expect(suggestedDateRange({ ...object, metadata: { suggestedDateRange: range } })).toBeNull();
  expect(suggestedTimeDimension([measure, object], metric)?.ref).toBe(time);
  expect(suggestedTimeDimension([object], "cube://production/finance/revenue")).toBeUndefined();
  expect(suggestedTimeDimension([object, { ...object, ref: "cube://production/manufacturing/shipment_date" }], metric)).toBeUndefined();
  const dbtTime = { ...object, ref: "dbt://production/dimensions/metric_time" };
  const dbtMetric = { ...measure, ref: "dbt://production/metrics/defects", time_dimension: dbtTime.ref };
  expect(suggestedTimeDimension([dbtTime, dbtMetric], dbtMetric.ref)?.ref).toBe(dbtTime.ref);
});

test("Recipe plan validation preserves provider period defaults without offering a data preview", async ({ page }) => {
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [
    measure, object,
    { ref: "cube://production/finance/date", title: "Accounting date", kind: "time_dimension" },
  ], hierarchies: {} } }));
  await page.route("**/api/methods", route => route.fulfill({ json: [] }));
  await page.route("**/api/sources/current/readiness", route => route.fulfill({ json: { metrics: [] } }));
  const scope = { date_range: ["2022-04-01", "2022-06-30"], time_dimension: time };
  const writes: string[] = [];
  page.on("request", request => {
    if (request.method() !== "GET" && request.url().includes("/api/")) writes.push(new URL(request.url()).pathname);
  });
  await page.route("**/api/recipes/defect-review/edit", route => route.fulfill({
    json: { ...baseRecipe, default_scope: scope },
  }));
  await page.route("**/api/recipes:compile", route => {
    const { recipe } = route.request().postDataJSON();
    expect(recipe.default_scope).toEqual(scope);
    return route.fulfill({ json: { status: "valid", diagnostics: [], recipe, plan: { steps: [] } } });
  });
  await page.goto("/recipes/defect-review/edit");
  await expect(page.getByLabel("미리보기 시작일", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("미리보기 종료일", { exact: true })).toHaveCount(0);
  const result = page.waitForResponse("**/api/recipes:compile");
  await page.getByRole("button", { name: "실행 계획 확인" }).click();
  expect((await result).status()).toBe(200);
  expect(writes).toEqual(["/api/recipes:compile"]);
});
