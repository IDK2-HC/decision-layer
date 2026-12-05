import { expect, test } from "../fixtures/offline-console";
import type { MethodManifest, Recipe, Run } from "../../lib/api";

const metric = "cube://local/sales/net";
const name = "common.rank_sales";
const manifest: MethodManifest = {
  name, label: "품목 순위", description: "순매출로 순위를 계산합니다.", version: "0.1.0",
  implementation: "python", kind: "query", execution: "hybrid",
  roles: { value: { kind: "measure", required: true, multiple:false, description:"순매출" } }, parameters: {},
  requires_period: true, outputs: ["table"],
};

test.beforeEach(async ({page}) => {
  await page.route("**/api/me", route => route.fulfill({json:{subject:"manager",role:"admin"}}));
  await page.route("**/api/me/permissions", route => route.fulfill({json:{caller:{role:"admin"},spaces:[]}}));
  await page.route("**/api/semantic/catalog", route => route.fulfill({json:{objects:[{ref:metric,kind:"measure",title:"순매출",public:true}]}}));
  await page.route("**/api/sources/current", route => route.fulfill({json:{deployment_mode:"local"}}));
  await page.route("**/api/sources/current/readiness", route => route.fulfill({json:{metrics:[]}}));
});

test("Method authoring hands source context to the selected client without a browser mutation", async ({page}) => {
  const code = 'def analyze(data):\n    return data.sort_values("value", ascending=False)\n';
  const guide = `---\nname: ${name}\nversion: 0.1.0\ndescription: Sort observed groups\n---\n# 순매출을 비교합니다\n`;
  const writes: string[] = [];
  page.on("request", request => {
    if (request.method() !== "GET" && request.url().includes("/api/")) writes.push(request.url());
  });
  await page.route("**/api/methods:capabilities", route => route.fulfill({json: { create: true }}));
  await page.route("**/api/tools", route => route.fulfill({json:{tools:[{ name, title:manifest.label, description:manifest.description, version:"0.1.0", implementation:"python", manifest }]}}));
  await page.route(`**/api/methods/${name}/source`, route => route.fulfill({json:{
    implementation:"python", authoring:"plain", version:"0.1.0", content:code, skill_markdown:guide, space:"sales",
    permissions:{write:true}, draft:null, history:[],
    code:{name,version:"0.1.0",origin:"managed",available:true,files:[{name:"method.py",content:code,sha256:"source"},{name:"decision_layer.methods.skills",content:"INTERNAL_SENTINEL",sha256:"helper"},{name:"SKILL.md",content:guide,sha256:"guide"}]},
  }}));
  await page.goto("methods/new");
  await expect(page.getByRole("link", { name: "Codex에서 열기" })).toHaveAttribute("href", /^codex:\/\/threads\/new\?prompt=/);
  await expect(page.getByRole("link", { name: "Claude Code에서 열기" })).toHaveAttribute("href", /^claude:\/\/code\/new\?q=/);
  await expect(page.getByRole("button", { name: "요청 복사" })).toBeVisible();
  await expect(page.getByRole("textbox")).toHaveCount(0);
  await page.goto(`methods/${name}`);
  await expect(page.getByRole("tab", { name: "method.py", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByLabel("이 분석의 작성 코드")).toContainText("data.sort_values");
  await expect(page.getByText("INTERNAL_SENTINEL", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "AI에서 수정", exact: true }).click();
  const href = await page.getByRole("link", { name: "Codex에서 열기" }).getAttribute("href");
  const prompt = new URL(href!).searchParams.get("prompt");
  expect(prompt).toContain(`${name}@0.1.0`);
  expect(prompt).toContain(`${new URL(page.url()).origin}/mcp`);
  expect(prompt).toContain("sales");
  expect(prompt).not.toContain(code);
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "SKILL.md", exact: true }).click();
  await expect(page.getByRole("tabpanel", { name: "SKILL.md" }).getByRole("heading", { name: "순매출을 비교합니다" })).toBeVisible();
  expect(writes).toEqual([]);
});

test("authorized unpublished Method source remains resumable in an AI client", async ({page}) => {
  const guide = `---\nname: ${name}\nversion: 0.1.0\n---\nContinue this unpublished analysis.`;
  await page.route("**/api/tools", route => route.fulfill({json: {tools: []}}));
  await page.route(`**/api/methods/${name}/source`, route => route.fulfill({json: {
    implementation: "skill", version: null, draft: {version: "0.1.0", content: guide},
    permissions: {write: true}, space: "sales",
  }}));
  await page.goto(`methods/${name}`);
  await expect(page.getByRole("tabpanel", { name: "SKILL.md" })).toContainText("Continue this unpublished analysis.");
  await page.getByRole("button", { name: "AI에서 수정", exact:true}).click();
  const href = await page.getByRole("link", {name:"Codex에서 열기"}).getAttribute("href");
  expect(new URL(href!).searchParams.get("prompt")).toContain(name);
});

test("Recipe save reports diagnostics and activates directly without execution", async ({page}) => {
  let compilations = 0;
  const executionRequests: string[] = [];
  let saved: Recipe | null = null;
  const compile = (recipe: Recipe) => ({
    ...recipe, compiled_plan: {fingerprint:"exact-revision"},
    steps: recipe.steps.map(step => ({...step,bindings:{value:metric}})),
  });
  await page.route("**/api/methods", route => route.fulfill({json:[manifest]}));
  await page.route("**/api/recipes:compile", route => {
    compilations++;
    const {recipe} = route.request().postDataJSON();
    return route.fulfill({json:{status:"valid",diagnostics:[],recipe:compile(recipe),plan:{steps:[]}}});
  });
  await page.route("**/api/recipes/**/edit", route => route.fulfill({json:saved}));
  await page.route(/\/api\/recipes\/procedure-[a-z0-9]+$/, route => {
    if (route.request().method() !== "PUT") return route.fulfill({json:saved});
    const { recipe, base_version } = route.request().postDataJSON() as {recipe:Recipe; base_version:null};
    expect(base_version).toBeNull();
    const step = recipe.steps[0];
    expect(step.bindings).toEqual({});
    expect(step.uses).toBeUndefined();
    if (step.purpose?.includes("SKU-42")) return route.fulfill({status:422,json:{error:{
      code:"RECIPE_EDIT_ERROR",message:"Check the step instructions.",
      details:{diagnostics:[{code:"WHOLE_PART_SCOPE",step_id:step.id,message:"품목 전체 조회에는 제품코드 조건을 적용할 수 없습니다.",suggestion:"표준 품목 전체의 순매출을 비교합니다."}]},
    }}});
    saved = {...compile(recipe),status:"published"};
    return route.fulfill({json:saved});
  });
  await page.route(/\/api\/recipes:(?:confirm-preview|preview)$/, route => {
    executionRequests.push(route.request().url());
    return route.abort();
  });
  await page.goto("recipes/new");
  await page.getByRole("textbox",{name:/^제목/}).fill("품목 전체 순매출 검토");
  await page.getByRole("textbox",{name:/^설명/}).fill("평가 주 품목 전체의 순매출을 확인합니다.");
  await page.getByRole("button",{name:"분석 도구 추가",exact:true}).click();
  await page.getByRole("button",{name:/품목 순위/}).click();
  const instructions = page.getByRole("textbox",{name:"이 단계에서 할 일",exact:true});
  await instructions.fill("SKU-42 제품의 @순매출을 품목 전체로 비교합니다.");
  await page.getByRole("button",{name:"저장",exact:true}).click();
  await expect(page.getByText("실행 계획 차단",{exact:true})).toBeVisible();
  await expect(page.getByText("수정 문장 제안",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"이 단계 수정"}).click();
  await expect(instructions).toBeFocused();
  await instructions.fill("표준 품목 전체의 @순매출을 평가 주에 비교합니다.");
  await page.getByRole("button",{name:"저장",exact:true}).click();
  await expect(page.getByRole("heading",{name:"품목 전체 순매출 검토",exact:true})).toBeVisible();
  await expect(page).toHaveURL(/\/recipes\/procedure-[a-z0-9]+$/);
  expect(compilations).toBe(0);

  await page.getByRole("button",{name:"Recipe 편집",exact:true}).click();
  await page.getByRole("button",{name:"실행 계획 확인",exact:true}).click();
  await expect(page.getByText("실행 계획 검증 완료",{exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Recipe 전체 미리 실행"})).toHaveCount(0);
  expect(compilations).toBe(1);
  expect(executionRequests).toEqual([]);
});
