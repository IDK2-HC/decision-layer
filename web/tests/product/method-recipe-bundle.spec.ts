import { expect, test } from "../fixtures/offline-console";
import type { Recipe, Run } from "../../lib/api";

const team = "sales";
const name = "sales.weekly_change";
const code = "def calculate(value):\n    return value\n";

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("decision-layer.locale", "ko"));
  await page.route("**/api/me", route => route.fulfill({ json:{subject:"manager",role:"admin"} }));
  await page.route("**/api/me/permissions", route => route.fulfill({json:{caller:{role:"admin"},spaces:[{space_id:team,space_name:"영업",manage:true}]}}));
});

const candidateMember = "cube://local/sales/product_code";
const handoffMethods = [
  {name:"sales.ranks",label:"제품 순위",version:"1.0.0",implementation:"python",roles:{},parameters:{},outputs:[],selection_outputs:["ranks"]},
  {name:"sales.parts",label:"품목 전체 비교",version:"1.0.0",implementation:"skill",agent_executable:true,roles:{},parameters:{candidates:{label:"후보 제품"}},outputs:[],selection_outputs:["ranked_parts"]},
  {name:"sales.customers",label:"거래처 조사",version:"1.0.0",implementation:"python",roles:{},parameters:{filters:{label:"제품 필터"}},outputs:[],selection_outputs:["ranked_customers"]},
  {name:"sales.price",label:"가격 검토",version:"1.0.0",implementation:"python",roles:{},parameters:{filters:{label:"거래처 필터"}},outputs:[]},
  {name:"sales.stock",label:"재고",version:"1.0.0",implementation:"python",roles:{},parameters:{},outputs:[]},
  {name:"sales.market",label:"시장",version:"1.0.0",implementation:"python",roles:{},parameters:{},outputs:[]},
];
const handoffRecipe: Recipe = {
  name:"price-meeting",title:"주간 가격 회의",version:"1.3.0",description:"샘플 주간 가격을 검토합니다.",
  mode:"pipeline",space:team,status:"published",allowed_methods:[],routing:{use_for:[],do_not_use_for:[]},
  semantic_scope:{primary_metric:"cube://local/sales/net",related_metrics:[],preferred_dimensions:[],required_filters:[]},
  limits:{max_steps:12,max_queries:30},validators:[],
  steps:handoffMethods.map((method,index) => ({id:`step_${index+1}`,method:method.name,method_version:method.version,bindings:{},params:{}})),
};

test("Recipe graph shows only read-only projected handoffs with their matched input", async ({page}) => {
  const studio = "https://studio.example/#/schema";
  await page.route("**/api/methods", route => route.fulfill({json:handoffMethods}));
  await page.route("**/api/sources/current", route => route.fulfill({json:{deployment_mode:"shared",cube_studio_url:studio}}));
  await page.route("**/api/semantic/catalog", route => route.fulfill({json:{objects:[{ref:candidateMember,kind:"dimension",title:"제품코드",public:true}]}}));
  const answer = { method: "sales.agenda", version: "1.0.0" };
  const authored = {...handoffRecipe.steps[0], purpose:"@sales.product_code의 순위를 계산합니다.", bindings:{product:candidateMember}};
  await page.route("**/api/recipes/price-meeting", route => route.fulfill({json:{
    ...handoffRecipe, answer, steps: [authored, ...handoffRecipe.steps.slice(1)], handoffs: [
      {from_step_id:"step_1",to_step_id:"step_2",output:"ranks",target_input:"params.candidates",member:candidateMember},
      {from_step_id:"step_2",to_step_id:"step_3",output:"ranked_parts",target_input:"params.filters",member:candidateMember},
      {from_step_id:"step_3",to_step_id:"step_4",output:"ranked_customers",target_input:"params.filters",member:"cube://local/sales/customer_code"},
    ],
  }}));
  await page.goto("recipes/price-meeting");
  const fields = page.getByRole("region", { name:"이 단계에서 꼭 사용되는 Cube 지표·차원", exact:true });
  await expect(fields.getByRole("link",{name:"제품코드",exact:true})).toHaveCount(1);
  await expect(fields).not.toContainText("설정된 입력");
  await expect(fields.getByRole("link",{name:"Cube 모델 열기 ↗",exact:true})).toHaveAttribute("href",studio);
  if (page.viewportSize()!.width <= 720) {
    const expand = page.getByRole("button",{name:"크게 보기",exact:true});
    await expand.click();
    const full = page.getByRole("dialog",{name:"분석 흐름",exact:true});
    await expect(full.locator(".react-flow__node").first()).toBeVisible();
    await full.getByRole("button",{name:"닫기",exact:true}).click();
    await expect(expand).toBeFocused();
  }
  const handoffs = page.getByRole("button",{name:/^(후보 제품|제품 필터|거래처 필터)$/});
  await expect(handoffs).toHaveCount(3);
  await expect(handoffs.first()).toBeVisible();
  const cards = page.locator(".react-flow__node");
  await expect(cards).toHaveCount(7);
  const boxes = await cards.evaluateAll(nodes => Object.fromEntries(nodes.map(node => {
    const box = node.getBoundingClientRect();
    return [node.getAttribute("data-id"), { center:box.x + box.width / 2, top:box.y, right:box.right, left:box.left }];
  })));
  const main = boxes["step:0"];
  for (let index = 1; index < 4; index++) {
    expect(boxes[`step:${index}`].center).toBeCloseTo(main.center, 0);
    expect(boxes[`step:${index}`].top).toBeGreaterThan(boxes[`step:${index - 1}`].top);
  }
  expect(boxes["step:4"].right).toBeLessThan(boxes["step:3"].left);
  expect(boxes["step:5"].left).toBeGreaterThan(boxes["step:3"].right);
  await expect(page.locator('path[id="pending:0:1:params.candidates"]')).toHaveCSS("stroke-dasharray","2px, 4px");
  const crossing = await page.locator(".react-flow__edge-path").evaluateAll(paths => {
    const rects = [...document.querySelectorAll(".react-flow__node")].map(node => node.getBoundingClientRect());
    return paths.some(node => {
      const path = node as SVGPathElement;
      const matrix = path.getScreenCTM();
      if (!matrix) return false;
      for (let position = 0; position < path.getTotalLength(); position += 5) {
        const point = path.getPointAtLength(position).matrixTransform(matrix);
        if (rects.some(rect => point.x > rect.left + 4 && point.x < rect.right - 4 && point.y > rect.top + 4 && point.y < rect.bottom - 4)) return true;
      }
      return false;
    });
  });
  expect(crossing).toBe(false);
  await page.getByRole("button",{name:"후보 제품",exact:true}).click();
  const dialog = page.getByRole("dialog",{name:"예상 결과 전달"});
  await expect(dialog).toContainText("제품 순위");
  await expect(dialog).toContainText("품목 전체 비교");
  await expect(dialog).toContainText("후보 제품 · 제품코드");
  expect((await dialog.boundingBox())?.width).toBeLessThanOrEqual(600);
  await expect(dialog.locator(`a[href*="ref=${encodeURIComponent(candidateMember)}"]`)).toBeVisible();
  await expect(dialog.getByText("전달된 값",{exact:true})).toHaveCount(0);
  await dialog.getByRole("button", {name:"닫기"}).click();
  await expect(page.locator('aside h2[aria-live="polite"]')).toHaveText("품목 전체 비교");
});

test("Run graph replaces a pending handoff with recorded values, reason and query", async ({page}) => {
  const record = (index: number) => ({step:handoffRecipe.steps[index],method:handoffRecipe.steps[index].method,
    started_at:"2026-12-04T00:00:00Z",finished_at:"2026-12-04T00:00:02Z",result:{
      status:"success" as const,primary:null,artifacts:[],warnings:[],validation:[],provenance:{semantic_refs:[],queries:[]},
    }});
  const run: Run = {
    id:"handoff-run",plan:{question:"회의 준비를 검토해 주세요",scope:{}},recipe_snapshot:handoffRecipe,steps:[record(0)],
    caller:{subject:"manager",groups:[]},shared_with:[],status:"open",validation:[],created_at:"2026-12-04T00:00:00Z",
    awaiting_wiring:{step_id:"step_2",step_index:1,method:"sales.parts",open_inputs:{},uses:[],selections:{
      ranked_1_1:{step_id:"step_1",output:"ranks",target_input:"params.candidates",candidates:[{rank:1,path:[{member:candidateMember,value:"P001"}],score:10}]},
    }},
  };
  await page.route("**/api/methods", route => route.fulfill({json:handoffMethods}));
  await page.route("**/api/semantic/catalog", route => route.fulfill({json:{objects:[{ref:candidateMember,kind:"dimension",title:"제품코드",public:true}]}}));
  await page.route("**/api/runs/handoff-run", route => route.fulfill({json:run}));
  await page.goto("runs/handoff-run");
  await expect(page.locator('path[id="run:0>step_2"]')).toHaveCSS("stroke-dasharray","2px, 4px");
  const camera = page.locator(".react-flow__viewport");
  const beforeZoom = await camera.evaluate(element => (element as HTMLElement).style.transform);
  await page.getByRole("button", { name:"확대", exact:true }).click();
  await expect.poll(() => camera.evaluate(element => (element as HTMLElement).style.transform)).not.toBe(beforeZoom);
  await camera.evaluate(async element => {
    let latest = (element as HTMLElement).style.transform;
    let unchanged = 0;
    for (let frame = 0; frame < 40 && unchanged < 3; frame++) {
      await new Promise(requestAnimationFrame);
      const current = (element as HTMLElement).style.transform;
      unchanged = current === latest ? unchanged + 1 : 0;
      latest = current;
    }
  });
  const zoomed = await camera.evaluate(element => (element as HTMLElement).style.transform);
  await page.getByRole("button",{name:"후보 제품",exact:true}).click();
  const pending = page.getByRole("dialog",{name:"결과 전달 대기"});
  await expect(pending).toContainText("후보 제품");
  await expect(pending.getByText("전달된 값",{exact:true})).toHaveCount(0);

  const filters = [{member:candidateMember,operator:"equals",values:["P001"]}];
  const receiving = record(1);
  run.steps.push({...receiving,result:{...receiving.result,provenance:{semantic_refs:[candidateMember],queries:[{
    provider:"cube",instance:"local",native_query:{filters},compiled_sql:"SELECT product_code FROM sales",rows:1,elapsed_ms:100,
  }]}},input_resolutions:[{field:"params.candidates",source:{source:"selection",name:"ranked_1_1"},resolved:filters,
    selection:{step_id:"step_1",output:"ranks",ranks:[1],reason:"순매출 증가액이 가장 컸습니다."}}]});
  run.awaiting_wiring = null;
  run.status = "completed";
  const recorded = page.getByRole("dialog",{name:"기록된 결과 전달"});
  await expect(recorded).toContainText("제품코드 = P001");
  await expect.poll(() => camera.evaluate(element => (element as HTMLElement).style.transform)).toBe(zoomed);
  await expect(recorded).toContainText("순매출 증가액이 가장 컸습니다.");
  await expect(recorded.getByRole("link", { name: "제품코드" })).toHaveAttribute("href", new RegExp(`ref=${encodeURIComponent(candidateMember)}`));
  await recorded.getByText("받는 단계의 쿼리",{exact:true}).click();
  await expect(recorded).toContainText("SELECT product_code FROM sales");
  await recorded.getByRole("button",{name:"닫기",exact:true}).click();
  await expect(page.locator('path[id="run:0>step_2"]')).toHaveCSS("stroke-dasharray","none");
});

test("fit contains card and handoff bounds after a viewport resize", async ({ page }) => {
  await page.route("**/api/methods", route => route.fulfill({json:handoffMethods}));
  await page.route("**/api/semantic/catalog", route => route.fulfill({json:{objects:[]}}));
  await page.route("**/api/recipes/fit-meeting", route => route.fulfill({json:{
    ...handoffRecipe, name:"fit-meeting", answer:{method:"sales.agenda",version:"1.0.0"}, handoffs: [
      {from_step_id:"step_1",to_step_id:"step_2",output:"ranks",target_input:"params.candidates",member:candidateMember},
      {from_step_id:"step_2",to_step_id:"step_3",output:"ranked_parts",target_input:"params.filters",member:candidateMember},
      {from_step_id:"step_3",to_step_id:"step_4",output:"ranked_customers",target_input:"params.filters",member:candidateMember},
      {from_step_id:"step_1",to_step_id:"step_4",output:"장거리 연결",target_input:"params.filters",member:candidateMember},
    ],
  }}));
  await page.goto("recipes/fit-meeting");
  const detour = page.locator('path[id="pending:0:3:params.filters"]');
  await expect(detour).toHaveAttribute("d", / C /);
  const contained = () => page.locator(".react-flow").evaluate(pane => {
    const local = pane.getBoundingClientRect();
    const labels = [...pane.querySelectorAll(".react-flow__edgelabel-renderer button")];
    const content = [...pane.querySelectorAll(".react-flow__node"), ...labels];
    const clipped = content.flatMap(element => {
      const box = element.getBoundingClientRect();
      if (box.left >= local.left && box.right <= local.right && box.top >= local.top && box.bottom <= local.bottom) return [];
      return [{label:element.textContent, left:box.left-local.left, right:local.right-box.right, top:box.top-local.top, bottom:local.bottom-box.bottom}];
    });
    return { labels:labels.length, total:content.length, clipped };
  });
  await expect.poll(contained).toEqual({labels:4,total:11,clipped:[]});
  await page.setViewportSize({width:817,height:760});
  await expect.poll(contained).toEqual({labels:4,total:11,clipped:[]});
  await page.getByRole("button",{name:"전체 보기",exact:true}).click();
  await expect.poll(contained).toEqual({labels:4,total:11,clipped:[]});
});

test("Run settings preserve separate table periods and avoid duplicate field bindings", async ({ page }) => {
  const ref = "cube://local/sales/net";
  const table = (period: string[]) => ({period,semantic_refs:{primary:ref}});
  await page.route("**/api/semantic/catalog", route => route.fulfill({json:{objects:[{ref,kind:"measure",title:"순매출",public:true}]}}));
  await page.route("**/api/methods", route => route.fulfill({json:handoffMethods}));
  await page.route("**/api/runs/evidence-fields", route => route.fulfill({json:{
    id:"evidence-fields",plan:{question:"기간별 지표",scope:{}},status:"completed",caller:{subject:"manager",groups:[]},shared_with:[],validation:[],created_at:"2026-12-04T00:00:00Z",
    steps:[{step:{id:"step_1",method:"sales.ranks",bindings:{metric:ref},params:{}},method:"sales.ranks",
      result:{status:"success",artifacts:[],warnings:[],validation:[],provenance:{semantic_refs:[ref],queries:[],runtime:{"python.resolved_inputs":JSON.stringify({
        current:table(["2026-11-23","2026-11-29"]),comparison:table(["2026-11-16","2026-11-22"]),
      })}}},
    }],
  }}));
  await page.goto("runs/evidence-fields");
  await page.getByRole("tab",{name:"사용한 설정",exact:true}).click();
  const section = page.getByRole("region",{name:"Cube 필드",exact:true});
  await expect(section.locator('a[href*="/catalog?ref="]')).toHaveCount(2);
  await expect(section).toContainText("2026-11-23 ~ 2026-11-29");
  await expect(section).toContainText("2026-11-16 ~ 2026-11-22");
  await expect(section.locator("dd").filter({hasText:"순매출"})).toHaveCount(2);
});

test("a checked edge can be rewired and removed from its receiving instruction", async ({page}) => {
  const original = {from_step_id: "step_1", to_step_id: "step_3", output: "순위표", target_input: "filters", member: candidateMember};
  const draft: Recipe = {
    ...handoffRecipe, name: "receiving-step", status: "published", authoring: "natural",
    handoffs: [original],
    steps: handoffRecipe.steps.slice(0, 3).map((step, index) => ({
      ...step, purpose: ["제품 순위를 집계합니다.", "품목 기준으로 다시 집계합니다.", "앞 단계 결과로 거래처를 조사합니다."][index],
    })),
  };
  const checked: Recipe[] = [];
  await page.route("**/api/methods", route => route.fulfill({json:handoffMethods}));
  await page.route("**/api/semantic/catalog", route => route.fulfill({json:{objects:[]}}));
  await page.route("**/api/recipes/receiving-step/edit", route => route.fulfill({json:draft}));
  await page.route("**/api/recipes:compile", route => {
    const recipe = route.request().postDataJSON().recipe as Recipe;
    checked.push(recipe);
    if (recipe.steps[2].purpose?.includes("[[no-step-result]]")) {
      return route.fulfill({json:{status:"needs_input",diagnostics:[{code:"REQUIRED_INPUT_UNRESOLVED",step_id:"step_3",message:"앞 단계가 필요합니다."}]}});
    }
    return route.fulfill({json:{status:"valid",diagnostics:[],recipe,plan:{handoffs:[{...original,from_step_id:"step_2"}]}}});
  });
  await page.goto("recipes/receiving-step/edit");
  await page.getByRole("textbox", {name:/^설명/}).fill("회의 설명을 수정합니다.");
  await page.getByRole("button", {name:"순위표", exact:true}).click();
  const details = page.getByRole("dialog", {name:"예상 결과 전달"});
  await details.getByLabel("결과를 가져올 단계 변경").selectOption("1");
  const instruction = page.getByRole("textbox", {name:"이 단계에서 할 일", exact:true});
  await expect(instruction).toHaveValue("앞 단계 결과로 거래처를 조사합니다.");
  await expect(page.getByRole("list", {name:"사용하는 이전 결과"})).toContainText("품목 전체 비교");
  await page.getByRole("button", {name:"실행 계획 확인", exact:true}).click();
  await expect.poll(() => checked.at(-1)?.steps[2].purpose).toContain("[[step:step_2]]");
  expect(checked.at(-1)?.steps[2].uses ?? []).toEqual([]);
  await page.getByRole("button", {name:"순위표", exact:true}).click();
  await details.getByRole("button", {name:"연결 끊기", exact:true}).click();
  await expect(instruction).toHaveValue("앞 단계 결과로 거래처를 조사합니다.");
  await expect(page.getByText("이전 결과를 사용하지 않음", {exact:true})).toBeVisible();
  await page.getByRole("button", {name:"실행 계획 확인", exact:true}).click();
  await expect.poll(() => checked.at(-1)?.steps[2].purpose).toContain("[[no-step-result]]");
  await expect(page.getByText("앞 단계가 필요합니다.", {exact:true})).toBeVisible();
  await expect(page.getByRole("button", {name:"순위표", exact:true})).toHaveCount(0);
});

test("a legacy Recipe keeps its read-only graph and version", async ({page}) => {
  await page.route("**/api/methods", route => route.fulfill({json:handoffMethods}));
  const legacy = {...handoffRecipe, steps:handoffRecipe.steps.map((step,index) => index === 1 ? {...step,uses:["step_1"]} : step)};
  await page.route("**/api/recipes/price-meeting/edit", route => route.fulfill({json:legacy}));
  await page.route("**/api/recipes/price-meeting", route => route.fulfill({json:legacy}));
  await page.goto("recipes/price-meeting/edit");
  await expect(page.getByText("저장된 Recipe와 실행 기록을 볼 수 있습니다.", {exact:true})).toBeVisible();
  await page.getByRole("link", {name:"Recipe 보기", exact:true}).click();
  await expect(page.locator(".react-flow__node")).toHaveCount(6);
  await expect(page.getByText("v1.3.0", {exact:true})).toBeVisible();
  await expect(page.getByRole("button", {name:"Recipe 편집", exact:true})).toHaveCount(0);
  await expect(page.getByRole("heading", {name:"지금 실행", exact:true})).toHaveCount(0);
});

test("step inputs distinguish governed fields, verified table ports, and a stale link", async ({ page }) => {
  const metric = "cube://local/sales/net";
  const date = "cube://local/sales/day";
  const hidden = "cube://local/sales/private_field";
  const methods = [handoffMethods[0], {
    ...handoffMethods[2], requires_period: true,
    parameters: { shipments: { type: "table", label: "검토 입력" } },
    data_inputs: { review: { measures: ["weight"], period_parameter: "current" } },
    roles: { weight: { required: true, input_contract: {
      version: 1, source: "catalog", unit: "kg", reason: "출고중량",
      allowed_refs: [metric, hidden], fixed_reason: "승인된 산식 기준",
    } } },
  }];
  const edge = { from_step_id: "step_1", to_step_id: "step_2", output: "상품별 출고표",
    target_input: "shipments", member: null, kind: "port" as const };
  const draft: Recipe = {
    ...handoffRecipe, name: "verify-step-inputs", authoring: "natural",
    steps: [
      { ...handoffRecipe.steps[0], purpose: "상품별 출고량을 계산합니다." },
      { ...handoffRecipe.steps[2], id: "step_2", purpose: "@sales.net을 확인합니다.",
        bindings: { weight: metric }, params: { current: { source: "period", expression: "evaluation" } } },
    ],
    handoffs: [{ ...edge, output: "stale legacy output" }],
    compiled_plan: { handoffs: [edge] },
  };
  await page.route("**/api/methods", route => route.fulfill({ json: methods }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [
    { ref: metric, kind: "measure", title: "출고중량", time_dimension: date, public: true },
    { ref: date, kind: "time_dimension", title: "출고일", public: true },
    { ref: hidden, kind: "measure", title: "숨긴 필드", public: false },
  ] } }));
  await page.route("**/api/recipes/verify-step-inputs/edit", route => route.fulfill({ json: draft }));
  await page.goto("recipes/verify-step-inputs/edit");
  await page.getByRole("button", { name: "상품별 출고표", exact: true }).click();
  await page.getByRole("dialog", { name: "예상 결과 전달" }).getByRole("button", { name: "닫기", exact: true }).click();
  await expect(page.getByRole("heading", { name: "이전 단계 전달 결과 (입력)", exact: true })).toBeVisible();
  const links = page.getByRole("list", { name: "사용하는 이전 결과" });
  await expect(links).toContainText("계획된 표 전달");
  await links.getByText("출력과 수신 슬롯").click();
  await expect(links).toContainText("상품별 출고표 → 검토 입력");
  await expect(links).not.toContainText("stale legacy output");
  const fields = page.getByRole("region", { name: "이 단계에서 꼭 사용되는 Cube 지표·차원", exact: true });
  await expect(fields.getByRole("link", { name: "출고중량", exact: true })).toHaveCount(1);
  await expect(fields).toContainText("@로 명시");
  await expect(fields.getByRole("link", { name: "출고일", exact: true })).toHaveCount(0);
  await fields.getByText("입력 계약과 기간").click();
  await expect(fields).toContainText("review");
  await expect(fields).toContainText("출고일");
  await expect(fields).toContainText("승인된 산식 기준");
  await expect(fields).not.toContainText(hidden);
  await page.getByRole("textbox", { name: "이 단계에서 할 일", exact: true }).fill("추가 확인합니다.");
  await expect(page.getByText("이전 확인 결과 · 재확인 필요", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "상품별 출고표", exact: true })).toHaveCount(0);
  await expect(fields).toContainText("연결 필요");
});
