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
  const fields = page.getByRole("region", { name:"이 단계에서 사용하는 데이터(Cube 지표·차원)", exact:true });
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

test("step instructions show governed fields next to verified earlier results", async ({ page }) => {
  const metric = "cube://local/sales/net";
  const category = "cube://local/sales/channel";
  const optional = "cube://local/sales/customer_group";
  const recordedTime = "cube://local/sales/registered_date";
  const date = "cube://local/sales/day";
  const hidden = "cube://local/sales/private_field";
  const methods = [handoffMethods[0], {
    ...handoffMethods[2], requires_period: true,
    parameters: { shipments: { type: "table", label: "검토 입력" } },
    data_inputs: { review: { label: "평가 주 출고", measures: ["weight"], dimensions: ["recorded"], period_parameter: "current", whole_period: "week" } },
    roles: { segment: { required: true }, weight: { required: true, input_contract: {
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
      { ...handoffRecipe.steps[2], id: "step_2", purpose: "@sales.net과 @sales.customer_group을 확인합니다.",
        bindings: { weight: metric, segment: category, recorded: recordedTime }, params: { current: { source: "period", expression: "period" }, filter: category } },
    ],
    handoffs: [{ ...edge, output: "stale legacy output" }],
    compiled_plan: { handoffs: [edge] },
  };
  await page.route("**/api/methods", route => route.fulfill({ json: methods }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [
    { ref: metric, kind: "measure", title: "출고중량", time_dimension: date, public: true },
    { ref: category, kind: "dimension", title: "출고 채널", public: true },
    { ref: optional, kind: "dimension", title: "고객 분류", public: true },
    { ref: recordedTime, kind: "time_dimension", title: "시스템 등록일", public: true },
    { ref: date, kind: "time_dimension", title: "출고일", public: true },
    { ref: hidden, kind: "measure", title: "숨긴 필드", public: false },
  ] } }));
  await page.route("**/api/recipes/verify-step-inputs/edit", route => route.fulfill({ json: draft }));
  await page.goto("recipes/verify-step-inputs/edit");
  await page.getByRole("button", { name: "상품별 출고표", exact: true }).click();
  await page.getByRole("dialog", { name: "예상 결과 전달" }).getByRole("button", { name: "닫기", exact: true }).click();
  const earlier = page.getByRole("region", { name: "앞 단계에서 가져오는 데이터", exact: true });
  await expect(earlier).toBeVisible();
  const links = page.getByRole("list", { name: "사용하는 이전 결과" });
  await expect(links).toContainText("‘상품별 출고표’ 표를 ‘검토 입력’에 사용합니다.");
  const management = earlier.getByRole("combobox", { name: "앞 단계 결과 관리", exact: true });
  await expect(management.locator("option").first()).toHaveText("할 작업 선택");
  await expect(links).not.toContainText("stale legacy output");
  const panel = page.getByRole("region", { name: "단계 설정", exact: true });
  const dates = panel.getByRole("region", { name: "조회 기준 및 날짜", exact: true });
  await expect(dates).toContainText("평가 주 출고");
  await expect(dates).toContainText("시스템 등록일");
  await expect(dates).toContainText("출고일");
  await expect(dates).toContainText("확인 필요");
  await expect(dates).not.toContainText("연결된 날짜 열");
  await expect(dates).not.toContainText(/\breview\b|\bperiod\b|\bcurrent\b/);
  await expect(panel.getByRole("heading", { level: 3 })).toHaveText([
    "이 단계에서 할 일", "앞 단계에서 가져오는 데이터", "이 단계에서 사용하는 데이터(Cube 지표·차원)", "조회 기준 및 날짜",
  ]);
  await expect(panel.getByRole("combobox", { name: "연결할 입력" })).toHaveCount(0);
  const instruction = panel.getByRole("textbox", { name: "이 단계에서 할 일", exact: true });
  await expect(instruction).toHaveValue("@출고중량과 @고객 분류을 확인합니다.\n\n@출고 채널 @시스템 등록일");
  await expect(instruction).not.toHaveValue(/private_field|숨긴 필드/);
  await instruction.fill(`${await instruction.inputValue()}\n추가 확인합니다.`);
  await expect(earlier.getByRole("status")).toContainText("이전 확인 결과 · 재확인 필요");
  await expect(earlier.getByText("이전 결과를 사용하지 않음", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "상품별 출고표", exact: true })).toHaveCount(0);
});

test("step fields use catalog titles in blue mentions and plain links", async ({ page }) => {
  const product = "cube://local/sales/product_code";
  const other = "cube://local/pricing/product_code";
  const warehouse = "cube://local/sales/warehouse_code";
  const date = "cube://local/sales/shipped_at";
  const privateField = "cube://local/private/secret";
  const objects = [
    { ref: product, kind: "dimension", title: "제품코드", metadata: { catalog_models: [{ name: "sales", title: "주간 판매" }] } },
    { ref: other, kind: "dimension", title: "제품코드", metadata: { catalog_models: [{ name: "pricing", title: "승인 단가" }] } },
    { ref: warehouse, kind: "dimension", title: "출고창고코드" },
    { ref: date, kind: "time_dimension", title: "출고일" },
    { ref: privateField, kind: "dimension", title: "비공개" },
  ].map(field => ({ ...field, public: field.ref !== privateField }));
  const method = { ...handoffMethods[0], roles: {
    when: { kind: "time_dimension" }, current: { kind: "dimension" }, prior: { kind: "dimension" },
  },
    parameters: { filters: { type: "filters", default: [{ member: warehouse, operator: "set" }] } } };
  const step = { ...handoffRecipe.steps[0], purpose: "@sales.product_code별 출고를 비교합니다.",
    field_refs: [product], bindings: { when: date, current: product, prior: product }, params: {} };
  const draft = { ...handoffRecipe, name: "inline-field-titles", authoring: "natural", steps: [step] };
  let checked: Recipe | undefined;
  await page.route("**/api/methods", route => route.fulfill({ json: [method] }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects } }));
  await page.route("**/api/recipes/inline-field-titles/edit", route => route.fulfill({ json: draft }));
  await page.route("**/api/recipes:compile", route => {
    checked = route.request().postDataJSON().recipe;
    return route.fulfill({ json: { status: "valid", diagnostics: [], plan: { handoffs: [] } } });
  });
  await page.goto("recipes/inline-field-titles/edit");
  await page.getByRole("button", { name: /^1단계 · 제품 순위/ }).click();
  const panel = page.getByRole("region", { name: "단계 설정", exact: true });
  const body = panel.getByRole("textbox", { name: "이 단계에서 할 일", exact: true });
  await expect(body).toHaveValue(/@제품코드 \(주간 판매\)별 출고를 비교합니다\.[\s\S]*@출고창고코드/);
  await expect(body).not.toHaveValue(/sales\.product_code|pricing\.product_code|secret|비공개/);
  for (const title of ["@제품코드 (주간 판매)", "@출고창고코드", "@출고일"]) {
    const mark = panel.locator("mark").filter({ hasText: title });
    await expect(mark).toHaveCount(1);
    await expect(mark).toHaveCSS("background-color", "rgb(224, 231, 255)");
  }
  const links = panel.getByRole("region", { name: "이 단계에서 사용하는 데이터(Cube 지표·차원)" });
  await expect(links.getByRole("listitem")).toHaveCount(3);
  await expect(links.getByRole("link", { name: "제품코드", exact: true })).toHaveAttribute("href", /catalog\?ref=/);
  await expect(links.getByRole("button")).toHaveCount(0);
  await expect(links.getByRole("combobox")).toHaveCount(0);
  await expect(panel.locator("details")).toHaveCount(0);
  await expect(panel.getByRole("region", { name: "조회 기준 및 날짜" })).toBeVisible();
  await expect(panel.getByRole("region", { name: "앞 단계에서 가져오는 데이터" })).toBeVisible();
  expect(checked).toBeUndefined();

  await body.focus();
  await body.evaluate((area: HTMLTextAreaElement) => area.setSelectionRange(area.value.length, area.value.length));
  await page.keyboard.press("Space");
  await page.keyboard.press("@");
  await page.keyboard.insertText("제품코드");
  const suggestions = page.getByRole("listbox");
  await expect(suggestions.getByRole("option", { name: /제품코드.*주간 판매/ })).toBeVisible();
  await expect(suggestions.getByRole("option", { name: /제품코드.*승인 단가/ })).toBeVisible();
  await expect(suggestions).not.toContainText(/sales\.product_code|pricing\.product_code/);
  await suggestions.getByRole("option", { name: /제품코드.*승인 단가/ }).click();
  await expect(panel.locator("mark").filter({ hasText: "@제품코드 (승인 단가)" })).toHaveCount(1);
  await page.getByRole("button", { name: "실행 계획 확인", exact: true }).click();
  await expect.poll(() => checked?.steps[0].purpose).toBe("@sales.product_code별 출고를 비교합니다.\n\n  @pricing.product_code");
  expect(checked?.steps[0]).toMatchObject({ field_refs: [product], bindings: step.bindings, params: {} });
});

test("inline mentions save a 3,000-character instruction and preserve unrelated bindings", async ({page}) => {
  await page.setViewportSize({ width: 320, height: 840 });
  const metric = "cube://local/sales/net";
  const date = "cube://local/sales/shipped_at";
  const secondDate = "cube://local/sales/recorded_at";
  const field = "cube://local/sales/category";
  const method = { ...handoffMethods[0], roles: { weight: { kind: "measure", label: "출고량" },
    when: { kind: "time_dimension", label: "날짜 기준" } },
    data_inputs: { snapshot: { date_role: "when", label: "현재 조회", period_parameter: "day" } } };
  const group = "cube://local/sales/product_group";
  const step = { ...handoffRecipe.steps[0], purpose: "검토합니다.", field_refs: [group],
    bindings: { weight: metric, when: date, filter: [group, "$scope.preferred_dimensions.0"] },
    params: { day: { source: "period", expression: "today" }, option: 7 } };
  const draft: Recipe = { ...handoffRecipe, name: "independent-step-fields", authoring: "natural", steps: [step] };
  const checked: Recipe[] = [];
  await page.route("**/api/methods", route => route.fulfill({ json: [method] }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [
    { ref: metric, kind: "measure", title: "출고중량", public: true },
    { ref: date, kind: "time_dimension", title: "출고일", public: true },
    { ref: secondDate, kind: "time_dimension", title: "등록일", public: true },
    { ref: field, kind: "dimension", title: "분류", public: true },
    { ref: group, kind: "dimension", title: "제품군", public: true },
  ] } }));
  await page.route("**/api/recipes/independent-step-fields/edit", route => route.fulfill({ json: draft }));
  await page.route("**/api/recipes:compile", route => {
    checked.push(route.request().postDataJSON().recipe as Recipe);
    return route.fulfill({ json: { status: "valid", diagnostics: [], plan: { handoffs: [] } } });
  });
  await page.goto("recipes/independent-step-fields/edit");
  await page.getByRole("button", { name: /^1단계 · 제품 순위/ }).click();
  const text = page.getByRole("textbox", { name: "이 단계에서 할 일", exact: true });
  await expect(text).toHaveValue("검토합니다.\n\n@출고중량 @출고일 @제품군");
  await text.fill(`${await text.inputValue()} @sales.rec`);
  await expect(text).toHaveValue("검토합니다.\n\n@출고중량 @출고일 @제품군 @sales.rec");
  const panel = page.getByRole("region", { name: "단계 설정", exact: true });
  const dates = panel.getByRole("region", { name: "조회 기준 및 날짜", exact: true });
  await expect(dates).toContainText("연결된 날짜 열 · 출고일");
  const body = "가".repeat(3000);
  const current = body + "\n\n@출고중량 @출고일 @제품군";
  const check = page.getByRole("button", { name: "실행 계획 확인", exact: true });
  await text.fill("가".repeat(2999));
  await text.evaluate((area: HTMLTextAreaElement) => area.setSelectionRange(area.value.length, area.value.length));
  await page.keyboard.insertText(" @123456789");
  await expect(text).toHaveValue("가".repeat(2999) + " @123456789");
  await expect(panel.getByText("3,010 / 3,000자.", { exact: false })).toBeVisible();
  await expect(check).toBeDisabled();
  await text.press("Escape");
  await text.fill(current);
  await text.evaluate((area: HTMLTextAreaElement) => area.setSelectionRange(area.value.length, area.value.length));
  await text.press("Space");
  await text.press("@");
  await expect(check).toBeDisabled();
  await page.keyboard.insertText("분류");
  await expect(page.getByRole("option", { name: /분류/ })).toBeVisible();
  await text.press("Enter");
  await expect(text).toHaveValue(current + " @분류 ");
  await expect(panel.getByRole("region", { name: "이 단계에서 사용하는 데이터(Cube 지표·차원)" })).toBeVisible();
  await expect(panel.getByRole("combobox", { name: "연결할 입력" })).toHaveCount(0);
  await expect(panel.getByRole("button", { name: /지시에서 .* 삭제/ })).toHaveCount(0);
  await page.getByRole("button", { name: "실행 계획 확인", exact: true }).click();
  await expect.poll(() => checked.at(-1)?.steps[0].field_refs).toEqual([group]);
  expect(checked.at(-1)?.steps[0]).toMatchObject({
    purpose: expect.stringMatching(/^가{3000}\s+@sales\.category$/),
    bindings: step.bindings, params: step.params,
  });

  await text.fill(current.replace(" @제품군", ""));
  await page.getByRole("button", { name: "실행 계획 확인", exact: true }).click();
  await expect.poll(() => checked.at(-1)?.steps[0].field_refs).toEqual([]);
  expect(checked.at(-1)?.steps[0].bindings).toEqual({ weight: metric, when: date, filter: ["$scope.preferred_dimensions.0"] });
  await text.fill(body + "\n\n@출고중량 ");
  await text.evaluate((area: HTMLTextAreaElement) => area.setSelectionRange(area.value.length, area.value.length));
  await text.press("@");
  await page.keyboard.insertText("등록일");
  await expect(page.getByRole("option", { name: /등록일.*날짜 기준/ })).toBeVisible();
  await text.press("Enter");
  await expect(dates).toContainText("연결된 날짜 열 · 등록일");
  await expect(panel).toContainText("입력이 바뀌었어요. 이 단계를 다시 확인해 주세요.");
  await page.getByRole("button", { name: "실행 계획 확인", exact: true }).click();
  await expect.poll(() => checked.at(-1)?.steps[0].bindings.when).toBe(secondDate);
  expect(checked.at(-1)?.steps[0]).toMatchObject({
    field_refs: [], bindings: { weight: metric, when: secondDate, filter: ["$scope.preferred_dimensions.0"] }, params: step.params,
  });
  await text.fill("가" + await text.inputValue());
  await expect(text).toHaveValue(body + "\n\n@출고중량 @등록일 (날짜 기준) ");
});

test("shared date connections can be removed, selected and undone independently", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 840 });
  const shipped = "cube://local/sales/shipped_at";
  const recorded = "cube://local/sales/recorded_at";
  const method = { ...handoffMethods[0], roles: {
    current: { kind: "time_dimension", label: "평가 주 기준" }, prior: { kind: "time_dimension", label: "직전 주 기준" },
  } };
  const step = { ...handoffRecipe.steps[0], purpose: "두 주를 비교합니다.", field_refs: [shipped],
    bindings: { current: shipped, prior: shipped }, params: { preserve: 7 } };
  const draft: Recipe = { ...handoffRecipe, name: "shared-date-slots", authoring: "natural", steps: [step] };
  let checked: Recipe | undefined;
  await page.route("**/api/methods", route => route.fulfill({ json: [method] }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [
    { ref: shipped, kind: "time_dimension", title: "출고일", public: true },
    { ref: recorded, kind: "time_dimension", title: "등록일", public: true },
  ] } }));
  await page.route("**/api/recipes/shared-date-slots/edit", route => route.fulfill({ json: draft }));
  await page.route("**/api/recipes:compile", route => {
    checked = route.request().postDataJSON().recipe;
    return route.fulfill({ json: { status: "valid", diagnostics: [], plan: { handoffs: [] } } });
  });
  await page.goto("recipes/shared-date-slots/edit");
  await page.getByRole("button", { name: /^1단계 · 제품 순위/ }).click();
  const text = page.getByRole("textbox", { name: "이 단계에서 할 일", exact: true });
  const currentTag = "@출고일 (평가 주 기준)";
  const priorTag = "@출고일 (직전 주 기준)";
  await expect(text).toHaveValue(`두 주를 비교합니다.\n\n${currentTag} ${priorTag}`);
  await text.evaluate((area: HTMLTextAreaElement) => {
    area.focus();
    area.setSelectionRange(area.value.length, area.value.length);
  });
  await text.press("Backspace");
  await expect(text).toHaveValue(`두 주를 비교합니다.\n\n${currentTag} `);
  await text.evaluate((area: HTMLTextAreaElement) => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(area, "붙여넣은 문장 @출고일");
    area.dispatchEvent(new InputEvent("input", { inputType: "insertFromPaste", bubbles: true }));
  });
  await expect(text).toHaveValue(`붙여넣은 문장 @출고일\n\n${currentTag}`);
  const check = page.getByRole("button", { name: "실행 계획 확인", exact: true });
  await check.click();
  await expect.poll(() => checked?.steps[0].bindings).toEqual({ current: shipped });
  expect(checked?.steps[0]).toMatchObject({ purpose: "붙여넣은 문장", field_refs: [shipped], params: step.params });

  const undo = page.getByRole("button", { name: "직전 주 기준 변경 되돌리기", exact: true });
  await undo.focus();
  await undo.press("Enter");
  await expect(text).toHaveValue(new RegExp(priorTag.replace(/[()]/g, "\\$&")));
  await check.click();
  await expect.poll(() => checked?.steps[0].bindings).toEqual(step.bindings);

  await text.focus();
  await text.evaluate((area: HTMLTextAreaElement) => area.setSelectionRange(area.value.length, area.value.length));
  await text.press("Space");
  await text.press("@");
  await page.keyboard.insertText("등록일");
  const option = page.getByRole("option", { name: /등록일.*직전 주 기준.*현재 출고일/ });
  await expect(option).toBeVisible();
  await text.press("ArrowDown");
  await text.press("Enter");
  await expect(page.getByRole("status").filter({ hasText: "직전 주 기준 · 출고일 → 등록일" })).toBeVisible();
  await check.click();
  await expect.poll(() => checked?.steps[0].bindings).toEqual({ current: shipped, prior: recorded });
  await undo.click();
  await check.click();
  await expect.poll(() => checked?.steps[0].bindings).toEqual(step.bindings);
  expect(checked?.steps[0]).toMatchObject({ field_refs: step.field_refs, params: step.params });
});

for (const shared of [false, true]) {
  test(`an authored date and undo with ${shared ? "two date roles" : "one date role"}`, async ({ page }, testInfo) => {
    const shipped = "cube://local/sales/shipped_at";
    const recorded = "cube://local/sales/recorded_at";
    const metric = "cube://local/sales/net";
    const method = { ...handoffMethods[0], roles: {
      when: { kind: "time_dimension", label: "비교 날짜" }, metric: { kind: "measure", label: "금액" },
      ...(shared ? { baseline: { kind: "time_dimension", label: "직전 날짜" } } : {}),
    } };
    const catalog = { objects: [
      { ref: shipped, kind: "time_dimension", title: "출고일", public: true },
      { ref: recorded, kind: "time_dimension", title: "등록일", public: true },
      { ref: metric, kind: "measure", title: "금액", public: true },
    ] };
    const other = { metric, ...(shared ? { baseline: shipped } : {}) };
    const purpose = "비교 기준 @sales.shipped_at 뒤 문장.\n[[no-step-result]]";
    const step: Recipe["steps"][number] = { ...handoffRecipe.steps[0], purpose,
      field_refs: [shipped, metric], bindings: { when: shipped, ...other }, params: {} };
    const draft: Recipe = { ...handoffRecipe, name: "authored-date", authoring: "natural", steps: [step] };
    const checks: Recipe[] = [];
    await page.route("**/api/methods", route => route.fulfill({ json: [method] }));
    await page.route("**/api/semantic/catalog", route => route.fulfill({ json: catalog }));
    await page.route("**/api/recipes/authored-date/edit", route => route.fulfill({ json: draft }));
    await page.route("**/api/recipes:compile", route => {
      checks.push(route.request().postDataJSON().recipe as Recipe);
      return route.fulfill({ json: { status: "valid", diagnostics: [], plan: { handoffs: [] } } });
    });
    await page.goto("recipes/authored-date/edit");
    await page.getByRole("button", { name: /^1단계 · 제품 순위/ }).click();
    const text = page.getByRole("textbox", { name: "이 단계에서 할 일", exact: true });
    const check = page.getByRole("button", { name: "실행 계획 확인", exact: true });
    const undo = page.getByRole("button", { name: "비교 날짜 변경 되돌리기", exact: true });
    const saveCheck = async (expected: Partial<typeof step>) => {
      const count = checks.length + 1;
      await check.click();
      await expect.poll(() => checks.length).toBe(count);
      await expect(check).toBeEnabled();
      expect(checks.at(-1)?.steps[0]).toMatchObject(expected);
    };
    await expect(text).toHaveValue(/^비교 기준 @출고일 뒤 문장/);
    await saveCheck(step);
    await text.focus();
    await text.evaluate((area: HTMLTextAreaElement) => area.setSelectionRange(area.value.length, area.value.length));
    await text.press("Space");
    await text.press("@");
    await page.keyboard.insertText("등록일");
    await expect(page.getByRole("option", { name: /등록일.*비교 날짜.*현재 출고일/ })).toBeVisible();
    await text.press("Enter");
    await expect(text).toHaveValue(shared ? /^비교 기준 @출고일 뒤 문장/ : /^비교 기준 @등록일 \(비교 날짜\) 뒤 문장/);
    const exchanged = { ...step, purpose: shared ? purpose : purpose.replace("shipped_at", "recorded_at"),
      bindings: { when: recorded, ...other }, field_refs: shared ? step.field_refs : [recorded, metric] };
    await saveCheck(exchanged);
    await undo.click();
    await saveCheck(step);
    await text.evaluate((area: HTMLTextAreaElement, label) => {
      area.focus();
      const end = area.value.indexOf(label) + label.length;
      area.setSelectionRange(end, end);
    }, shared ? "@출고일 (비교 날짜)" : "@출고일");
    await page.keyboard.press("Backspace");
    await expect(text).not.toHaveValue(shared ? /@출고일 \(비교 날짜\)/ : /@출고일/);
    await saveCheck({ ...step, purpose: shared ? purpose : purpose.replace("@sales.shipped_at", ""),
      bindings: other, field_refs: shared ? step.field_refs : [metric] });
    await undo.click();
    await expect(text).toHaveValue(/^비교 기준 @출고일 뒤 문장/);
    await saveCheck(step);

    const label = shared ? "@출고일 (비교 날짜)" : "@출고일";
    await text.evaluate((area: HTMLTextAreaElement, name) => {
      area.focus();
      const start = area.value.indexOf(name);
      area.setSelectionRange(start, start + name.length);
    }, label);
    await page.keyboard.press("@");
    await expect(check).toBeDisabled();
    await page.keyboard.insertText("등록일");
    await expect(page.getByRole("option", { name: /등록일.*비교 날짜.*현재 출고일/ })).toBeVisible();
    await expect(page.getByRole("listbox").getByRole("option")).toHaveCount(1);
    await page.keyboard.press("Enter");
    await saveCheck(exchanged);
    await undo.click();
    await expect(text).toHaveValue(/^비교 기준 @출고일 뒤 문장/);
    await saveCheck(step);
    await testInfo.attach("authored-date-payloads", { contentType: "application/json", body: JSON.stringify({ catalog, checks, shared }) });
  });
}

test("query dates follow effective period settings and show explicit Python date fields once", async ({ page }) => {
  const workDay = "cube://local/work/work_day";
  const monthStart = "cube://local/work/month_start";
  const period = (label: string, value?: string[], required = false) => ({ type: "date_range", label, default: value, required });
  const first = { ...handoffMethods[0], parameters: {
    tool: period("도구 기본 기간", ["2026-12-01", "2026-12-07"]),
    fixed: period("정해진 기간", ["2026-12-01", "2026-12-07"]),
    step: period("단계 지정 기간", ["2026-12-01", "2026-12-07"]),
    chosen: period("직접 선택 기간", undefined, true),
    required: period("미연결 기간", undefined, true),
  }, data_inputs: { observations: { period_parameter: "tool", label: "도구 기본 기간" } } };
  const second = { ...handoffMethods[1], parameters: {
    current: period("이번 조회 기간", ["2026-12-01", "2026-12-07"]),
    baseline: period("기준 조회 기간", ["2026-11-01", "2026-11-07"]),
  }, roles: { work_day: { kind: "time_dimension" }, month_start: { kind: "time_dimension" } } };
  const draft = { ...handoffRecipe, name: "date-settings", authoring: "natural", method_parameters: {
    [first.name]: { fixed: { fixed: ["2026-12-08", "2026-12-14"] } },
  }, inputs: { chosen: period("직접 선택 기간") }, steps: [
    { ...handoffRecipe.steps[0], method: first.name, bindings: {}, params: {
      step: ["2026-12-15", "2026-12-21"], chosen: { source: "input", name: "chosen" },
    } },
    { ...handoffRecipe.steps[1], method: second.name, bindings: { work_day: workDay, month_start: monthStart }, params: {} },
  ] };
  await page.route("**/api/methods", route => route.fulfill({ json: [first, second] }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [
    { ref: workDay, kind: "time_dimension", title: "작업일", public: true },
    { ref: monthStart, kind: "time_dimension", title: "월 기준일", public: true },
  ] } }));
  await page.route("**/api/recipes/date-settings/edit", route => route.fulfill({ json: draft }));
  await page.goto("recipes/date-settings/edit");
  await page.getByRole("button", { name: /^1단계 · 제품 순위/ }).click();
  const dates = page.getByRole("region", { name: "조회 기준 및 날짜", exact: true });
  const criterion = (label: string) => dates.getByRole("listitem").filter({ has: page.getByText(label, { exact: true }) });
  await expect(criterion("도구 기본 기간")).toContainText("2026-12-01 – 2026-12-07");
  await expect(criterion("정해진 기간")).toContainText("2026-12-08 – 2026-12-14");
  await expect(criterion("단계 지정 기간")).toContainText("2026-12-15 – 2026-12-21");
  await expect(criterion("직접 선택 기간")).toContainText("조회 기간 · 실행 시 선택");
  await expect(criterion("미연결 기간")).toContainText("조회 기간 확인 필요");
  await expect(dates.getByText("조회 기간 · 실행 시 선택", { exact: true })).toHaveCount(1);
  await page.getByRole("button", { name: /^2단계 · 품목 전체 비교/ }).click();
  await expect(dates.getByText("연결된 날짜 열 · 작업일, 월 기준일", { exact: true })).toHaveCount(1);
  await expect(criterion("이 단계에 연결된 날짜")).toContainText("작업일, 월 기준일");
  await expect(criterion("이번 조회 기간")).not.toContainText("작업일");
  await expect(criterion("기준 조회 기간")).not.toContainText("월 기준일");
  await expect(dates).not.toContainText("날짜 기준 확인 필요");
});

test("a protected step still shows the field link when edit permission is refused", async ({ page }) => {
  const draft = { ...handoffRecipe, name: "protected-fields", authoring: "natural",
    steps: [{ ...handoffRecipe.steps[0], purpose: "품목을 확인합니다.", field_refs: [candidateMember] }] };
  await page.route("**/api/methods", route => route.fulfill({ json: handoffMethods }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [
    { ref: candidateMember, kind: "dimension", title: "품목", public: true },
  ] } }));
  await page.route("**/api/recipes/protected-fields", route => route.fulfill({ json: draft }));
  await page.route("**/api/recipes/protected-fields/edit", route => route.fulfill({ status: 403, json: { error: "RECIPE_PERMISSION_REQUIRED" } }));
  await page.goto("recipes/protected-fields");
  await page.getByRole("button", { name: "Recipe 편집", exact: true }).click();
  await expect(page.getByRole("alert").filter({ hasText: "이 단계는 볼 수 있어요. 수정하려면 팀의 편집 권한이 필요해요." })).toBeVisible();
  await expect(page.getByRole("region", { name: "이 단계에서 사용하는 데이터(Cube 지표·차원)" }).getByRole("link", { name: "품목" })).toHaveCount(1);
  await expect(page.getByRole("textbox", { name: "이 단계에서 할 일", exact: true })).toHaveCount(0);
});

test("canonical empty handoffs and the keyboard add control remain usable at 320px", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 320, height: 820 });
  const draft: Recipe = {
    ...handoffRecipe, name: "keyboard-earlier-results", authoring: "natural",
    compiled_plan: { handoffs: [] },
    handoffs: [{ from_step_id: "step_1", to_step_id: "step_2", output: "오래된 결과", target_input: "candidates", member: null }],
    steps: handoffRecipe.steps.slice(0, 2).map((step, index) => ({
      ...step, purpose: index === 0 ? "출고 품목을 정리합니다." : "대상 품목을 확인합니다.",
    })),
  };
  await page.route("**/api/methods", route => route.fulfill({ json: handoffMethods }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [] } }));
  await page.route("**/api/recipes/keyboard-earlier-results/edit", route => route.fulfill({ json: draft }));
  await page.goto("recipes/keyboard-earlier-results/edit");
  await page.getByRole("button", { name: /^2단계 · 품목 전체 비교/ }).click();
  const earlier = page.getByRole("region", { name: "앞 단계에서 가져오는 데이터", exact: true });
  await expect(earlier.getByText("이전 결과를 사용하지 않음")).toBeVisible();
  await expect(earlier).not.toContainText("오래된 결과");
  const add = earlier.getByRole("combobox", { name: "앞 단계 결과 추가", exact: true });
  await expect(add.locator("option").first()).toHaveText("앞 단계 선택");
  await page.getByRole("textbox", { name: "이 단계에서 할 일", exact: true }).focus();
  await page.keyboard.press("Tab");
  await expect(add).toBeFocused();
  if (testInfo.project.name === "mobile") await add.press("ArrowDown");
  else await add.selectOption("add:step_1");
  await expect(earlier.getByRole("list", { name: "사용하는 이전 결과" })).toContainText("제품 순위");
  await expect(earlier).toContainText("확인이 필요합니다");
  const overflows = await page.getByRole("region", { name: "단계 설정", exact: true }).evaluate(panel => panel.scrollWidth > panel.clientWidth);
  expect(overflows).toBe(false);
});

test("the right panel can change and disconnect a result without stripping unrelated inputs", async ({ page }) => {
  const original = { from_step_id: "step_1", to_step_id: "step_3", output: "상품별 순위", target_input: "filters",
    member: candidateMember, kind: "port" as const };
  const fixedFilter = { member: candidateMember, operator: "equals", values: ["P001"] };
  const draft: Recipe = {
    ...handoffRecipe, name: "manage-earlier-results", authoring: "natural", compiled_plan: { handoffs: [original] },
    steps: handoffRecipe.steps.slice(0, 3).map((step, index) => index === 2 ? {
      ...step, purpose: "출고 거래처를 확인합니다.",
      params: { filters: [{ source: "rows", step_id: "step_1", column: "product", top: 1 }, fixedFilter] },
    } : step),
  };
  const checked: Recipe[] = [];
  await page.route("**/api/methods", route => route.fulfill({ json: handoffMethods }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [] } }));
  await page.route("**/api/recipes/manage-earlier-results/edit", route => route.fulfill({ json: draft }));
  await page.route("**/api/recipes:compile", route => {
    const recipe = route.request().postDataJSON().recipe as Recipe;
    checked.push(recipe);
    const handoffs = recipe.steps[2].purpose?.includes("[[step:step_2]]") ? [{ ...original, from_step_id: "step_2" }] : [];
    return route.fulfill({ json: { status: "valid", diagnostics: [], recipe, plan: { handoffs } } });
  });
  await page.goto("recipes/manage-earlier-results/edit");
  await page.getByRole("button", { name: /^3단계 · 거래처 조사/ }).click();
  const earlier = page.getByRole("region", { name: "앞 단계에서 가져오는 데이터", exact: true });
  const picker = earlier.getByRole("combobox", { name: "앞 단계 결과 관리", exact: true });
  await expect(earlier.getByRole("combobox")).toHaveCount(1);
  await picker.focus();
  await expect(picker).toBeFocused();
  await picker.selectOption("change:step_1:step_2");
  await expect(earlier.getByRole("list")).toContainText("품목 전체 비교");
  await page.getByRole("button", { name: "실행 계획 확인", exact: true }).click();
  await expect.poll(() => checked.at(-1)?.steps[2].purpose).toBe("출고 거래처를 확인합니다.\n[[step:step_2]]");
  expect(checked.at(-1)?.steps[2].params).toEqual({ filters: [fixedFilter] });
  expect(checked.at(-1)?.steps[2].method_version).toBe("1.0.0");
  await picker.selectOption("disconnect:step_2");
  await expect(earlier.getByText("이전 결과를 사용하지 않음", { exact: true })).toBeVisible();
  await expect(earlier.getByRole("combobox", { name: "앞 단계 결과 추가", exact: true }).locator("option").first()).toHaveText("앞 단계 선택");
  await expect(earlier.getByRole("status")).toHaveCount(0);
  await page.getByRole("button", { name: "실행 계획 확인", exact: true }).click();
  await expect.poll(() => checked.at(-1)?.steps[2].purpose).toBe("출고 거래처를 확인합니다.\n[[no-step-result]]");
  expect(checked.at(-1)?.steps[2].params).toEqual({ filters: [fixedFilter] });
});

test("new canonical handoffs override the saved snapshot in the flow and right panel", async ({ page }) => {
  const original = { from_step_id: "step_1", to_step_id: "step_3", output: "이전 순위표", target_input: "filters",
    member: candidateMember, kind: "port" as const };
  const draft: Recipe = {
    ...handoffRecipe, name: "refresh-earlier-results", authoring: "natural",
    compiled_plan: { handoffs: [original] }, steps: handoffRecipe.steps.slice(0, 3).map((step, index) => index === 2 ? {
      ...step, params: { filters: { source: "rows", step_id: "step_1", column: "product", top: 1 } },
    } : step),
  };
  let checks = 0;
  await page.route("**/api/methods", route => route.fulfill({ json: handoffMethods }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [] } }));
  await page.route("**/api/recipes/refresh-earlier-results/edit", route => route.fulfill({ json: draft }));
  await page.route("**/api/recipes:compile", route => {
    const handoffs = ++checks === 2 ? [{ ...original, output: "새 순위표", from_step_id: "step_2" }] : [];
    return route.fulfill({ json: { status: "valid", diagnostics: [], recipe: draft, plan: { handoffs } } });
  });
  await page.goto("recipes/refresh-earlier-results/edit");
  await page.getByRole("button", { name: /^3단계 · 거래처 조사/ }).click();
  const earlier = page.getByRole("region", { name: "앞 단계에서 가져오는 데이터", exact: true });
  const check = page.getByRole("button", { name: "실행 계획 확인", exact: true });
  await expect(earlier).toContainText("이전 순위표");
  await check.click();
  await expect(earlier).toContainText("이전 결과를 사용하지 않음");
  await expect(page.getByRole("button", { name: "이전 순위표", exact: true })).toHaveCount(0);
  await check.click();
  await expect(earlier).toContainText("새 순위표");
  await expect(earlier).toContainText("품목 전체 비교");
  await expect(page.getByRole("button", { name: "새 순위표", exact: true })).toBeVisible();
  await page.getByRole("button", { name: /^2단계 · 품목 전체 비교/ }).click();
  await page.getByRole("textbox", { name: "이 단계에서 할 일", exact: true }).fill("품목 비교 지시를 바꿉니다.");
  await page.getByRole("button", { name: /^3단계 · 거래처 조사/ }).click();
  const inferred = page.locator('.react-flow__edge-path[id^="narrow:0:2:filters"]');
  await expect(inferred).toHaveCount(1);
  await check.click();
  await expect(earlier).toContainText("이전 결과를 사용하지 않음");
  await expect(inferred).toHaveCount(0);
  await expect(page.getByRole("button", { name: "새 순위표", exact: true })).toHaveCount(0);
});

test("edits to different receiving steps retain both recheck notices", async ({ page }) => {
  const draft: Recipe = {
    ...handoffRecipe, name: "stale-earlier-results", authoring: "natural", steps: handoffRecipe.steps.slice(0, 4),
    compiled_plan: { handoffs: [
      { from_step_id: "step_1", to_step_id: "step_2", output: "첫 순위표", target_input: "candidates", member: null },
      { from_step_id: "step_3", to_step_id: "step_4", output: "둘째 순위표", target_input: "filters", member: null },
    ] },
  };
  await page.route("**/api/methods", route => route.fulfill({ json: handoffMethods }));
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [] } }));
  await page.route("**/api/recipes/stale-earlier-results/edit", route => route.fulfill({ json: draft }));
  await page.route("**/api/recipes:compile", route => route.fulfill({ json: { status: "valid", diagnostics: [], plan: { handoffs: [] } } }));
  await page.goto("recipes/stale-earlier-results/edit");
  const earlier = page.getByRole("region", { name: "앞 단계에서 가져오는 데이터", exact: true });
  const instruction = page.getByRole("textbox", { name: "이 단계에서 할 일", exact: true });
  const second = page.getByRole("button", { name: /^2단계 · 품목 전체 비교/ });
  const fourth = page.getByRole("button", { name: /^4단계 · 가격 검토/ });
  await second.click();
  await instruction.fill("첫 연결의 역할을 다시 확인합니다.");
  await expect(earlier.getByRole("status")).toContainText("제품 순위");
  await fourth.click();
  await instruction.fill("둘째 연결의 사용 범위를 확인합니다.");
  await expect(earlier.getByRole("status")).toContainText("거래처 조사");
  await second.click();
  await expect(earlier.getByRole("status")).toContainText("제품 순위");
  await expect(earlier.getByText("이전 결과를 사용하지 않음", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "실행 계획 확인", exact: true }).click();
  await expect(earlier.getByRole("status")).toHaveCount(0);
  await fourth.click();
  await expect(earlier.getByRole("status")).toHaveCount(0);
});
