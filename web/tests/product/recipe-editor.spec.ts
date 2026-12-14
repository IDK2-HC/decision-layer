import { expect, test } from "../fixtures/offline-console";
import type { Recipe } from "../../lib/api";

const metric = "cube://local/observations/value";
const method = { name: "query.trend", version: "2.0.0", label: "변화 추이", implementation: "python", description: "시간에 따른 변화",
  roles: { metric: { kind: "measure", required: true } }, parameters: {} };
const initial: Recipe = {
  name: "metric-review", version: "1.0.1", title: "주간 지표 검토", description: "지표 값 분석",
  status: "published", authoring: "natural", mode: "pipeline", routing: { use_for: [], do_not_use_for: [] },
  semantic_scope: { primary_metric: metric, preferred_dimensions: [], related_metrics: [], required_filters: [] },
  steps: [{ id: "trend", method: method.name, method_version: "1.0.0", purpose: "@observations.value 분석",
    bindings: { metric }, params: {} }],
  allowed_methods: [], validators: [], limits: { max_steps: 8, max_queries: 15 },
};

test.beforeEach(async ({page}) => {
  await page.addInitScript(() => localStorage.setItem("decision-layer.locale", "ko"));
  await page.route("**/api/methods", route => route.fulfill({json:[method]}));
  await page.route("**/api/semantic/catalog", route => route.fulfill({json:{objects:[{ref:metric,kind:"measure",title:"지표 값",public:true}]}}));
});

test("save activates a new version, and conflicts preserve unsaved text", async ({page}) => {
  let saved = initial;
  let conflict = true;
  const mutations: string[] = [];
  const baseVersions: string[] = [];
  page.on("request", request => {
    if (request.method() !== "GET" && request.url().includes("/api/")) {
      mutations.push(new URL(request.url()).pathname);
    }
  });
  await page.route("**/api/recipes/metric-review/edit", route => route.fulfill({json:saved}));
  await page.route("**/api/recipes/metric-review", route => {
    expect(route.request().method()).toBe("PUT");
    const request = route.request().postDataJSON();
    baseVersions.push(request.base_version);
    if (conflict) {
      return route.fulfill({status:409,json:{error:{code:"RECIPE_VERSION_CONFLICT",message:"다른 사람이 먼저 저장했습니다."}}});
    }
    saved = {...request.recipe, status:"published", version:baseVersions.length === 2 ? "1.0.2" : "1.0.3"};
    return route.fulfill({json:saved});
  });
  await page.goto("recipes/metric-review/edit");
  const description = page.getByRole("textbox", {name:/^설명/});
  const save = page.getByRole("button", {name:"저장", exact:true});
  await expect(save).toBeDisabled();
  await description.fill("편집 중이던 설명");
  await save.click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText("다른 사람이 먼저 저장했습니다.");
  await expect(description).toHaveValue("편집 중이던 설명");
  conflict = false;
  await save.click();
  await expect(page.getByText("저장됨 · v1.0.2", {exact:true})).toBeVisible();
  await description.fill("두 번째 수정");
  await save.click();
  await expect(page.getByText("저장됨 · v1.0.3", {exact:true})).toBeVisible();
  expect(baseVersions).toEqual(["1.0.1", "1.0.1", "1.0.2"]);
  expect(mutations).toEqual(Array(3).fill("/api/recipes/metric-review"));
  await expect(page.getByRole("button", {name:"발행 검토", exact:true})).toHaveCount(0);
  await expect(save).toBeDisabled();
});

test("an unavailable pinned Method can be retried in the Recipe inspector", async ({page}) => {
  await page.route("**/api/recipes/metric-review/edit", route => route.fulfill({json:initial}));
  let attempts = 0;
  let recovered = false;
  await page.route("**/api/methods/query.trend?version=1.0.0", route => {
    attempts++;
    return route.fulfill(!recovered
      ? {status:400,json:{error:{code:"INVALID_BINDING",message:"The recorded Method version is unavailable."}}}
      : {json:{...method,version:"1.0.0"}});
  });
  await page.goto("recipes/metric-review/edit");
  await page.locator('.react-flow__node[data-id="step:0"]').click();
  const inspector = page.getByRole("complementary", {name:"단계 설정"});
  await expect(inspector.getByRole("alert")).toContainText("The recorded Method version is unavailable.");
  const priorAttempts = attempts;
  recovered = true;
  await inspector.getByRole("button", {name:"다시 시도", exact:true}).click();
  await expect(inspector.getByRole("alert")).toHaveCount(0);
  await expect(inspector.getByRole("textbox", {name:"이 단계에서 할 일", exact:true})).toHaveValue("@지표 값 분석");
  expect(attempts).toBeGreaterThan(priorAttempts);
});

test("catalog suggestions open on @ and preserve Korean composition and the caret", async ({ page, context }) => {
  await page.route("**/api/recipes/metric-review/edit", route => route.fulfill({ json: initial }));
  await page.route("**/api/methods/query.trend?version=1.0.0", route => route.fulfill({ json: { ...method, version: "1.0.0" } }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [
    { ref: metric, kind: "measure", title: "지표 값", public: true },
    { ref: "cube://local/observations/product", kind: "dimension", title: "상품", public: true },
    { ref: "cube://local/private/secret", kind: "measure", title: "비공개", public: false },
  ] } }));
  await page.goto("recipes/metric-review/edit");
  const description = page.getByRole("textbox", { name: "설명", exact: true });
  await description.fill("");
  await page.keyboard.insertText("@");
  const suggestions = page.getByRole("listbox");
  await expect(suggestions.getByRole("option")).toHaveCount(3);
  await expect(suggestions.getByRole("option", { name: /모델.*observations/ })).toBeVisible();
  await description.press("ArrowDown");
  await expect(suggestions.getByRole("option", { name: /지표 값/ })).toHaveAttribute("aria-selected", "true");
  await description.press("ArrowUp");
  await description.press("Enter");
  await expect(description).toHaveValue("@observations ");

  await page.locator('.react-flow__node[data-id="step:0"]').click();
  const instruction = page.getByRole("textbox", { name: "이 단계에서 할 일", exact: true });
  await instruction.fill("기존 끝");
  await instruction.evaluate(node => (node as HTMLTextAreaElement).setSelectionRange(0, 0));
  const cdp = await context.newCDPSession(page);
  await cdp.send("Input.imeSetComposition", { text: "한", selectionStart: 1, selectionEnd: 1 });
  await cdp.send("Input.imeSetComposition", { text: "한글", selectionStart: 2, selectionEnd: 2 });
  await instruction.dispatchEvent("keydown", { key: "Enter", isComposing: true });
  await expect(suggestions).toHaveCount(0);
  await cdp.send("Input.insertText", { text: "한글" });
  await page.keyboard.insertText("@");
  await expect(suggestions.getByRole("option")).toHaveCount(2);
  await expect(suggestions.getByRole("option", { name: /모델.*observations/ })).toHaveCount(0);
  await page.keyboard.insertText("상");
  await expect(suggestions.getByRole("option")).toHaveCount(1);
  await expect(suggestions.getByRole("option")).toContainText("상품");
  await instruction.press("Tab");
  await expect(instruction).toHaveValue("한글@상품 기존 끝");
  expect(await instruction.evaluate(node => (node as HTMLTextAreaElement).selectionStart)).toBe("한글@상품 ".length);
  await page.keyboard.insertText("@");
  await expect(suggestions).toBeVisible();
  await instruction.press("Escape");
  await expect(suggestions).toHaveCount(0);
});

test("Recipe graph omits advanced-only inputs and shows only non-advanced Run inputs", async ({ page }) => {
  await page.route("**/api/methods/query.trend?version=1.0.0", route => route.fulfill({ json: { ...method, version: "1.0.0" } }));
  let current: Recipe = {
    ...initial,
    inputs: {
      tie_choice: { type: "string", required: false, description: "", ui_group: "advanced", label: "동률에서 사용자가 고른 공장그룹" },
    },
  };
  await page.route("**/api/recipes/metric-review/edit", route => route.fulfill({ json: current }));
  await page.goto("recipes/metric-review/edit");
  await expect(page.locator('.react-flow__node[data-id="step:0"]')).toBeVisible();
  await expect(page.locator('.react-flow__node[data-id="input"]')).toHaveCount(0);

  current = {
    ...initial,
    inputs: {
      tie_choice: { type: "string", required: false, description: "", ui_group: "advanced", label: "동률에서 사용자가 고른 공장그룹" },
      threshold_pct: { type: "number", required: true, description: "", ui_group: "basic", label: "반품률 임계치" },
    },
  };
  await page.reload();
  const inputNode = page.locator('.react-flow__node[data-id="input"]');
  await expect(inputNode).toBeVisible();
  await expect(inputNode).toContainText("반품률 임계치");
  await expect(inputNode).not.toContainText("동률에서 사용자가 고른 공장그룹");
});
