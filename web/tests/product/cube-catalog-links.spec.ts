import { expect, test } from "../fixtures/offline-console";

const value = "cube://local/orders/net_value";
const customer = "cube://local/orders/customer_key";
const saleDay = "cube://local/orders/order_day";
const shipDay = "cube://local/shipments/order_day";
const hidden = "cube://local/orders/hidden";
const members = [
  { ref:value, kind:"measure", title:"매출", data_type:"number", public:true },
  { ref:customer, kind:"dimension", title:"거래처코드", data_type:"string", public:true },
  { ref:saleDay, kind:"time_dimension", title:"기준일", data_type:"time", public:true },
  { ref:shipDay, kind:"time_dimension", title:"기준일", data_type:"time", public:true },
  { ref:hidden, kind:"dimension", title:"숨김 필드", data_type:"string", public:false },
];

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("decision-layer.locale", "ko"));
  await page.route("**/api/me", route => route.fulfill({json:{subject:"manager",role:"admin"}}));
  await page.route("**/api/me/permissions", route => route.fulfill({json:{caller:{role:"admin"},spaces:[]}}));
  await page.route("**/api/semantic/catalog", route => route.fulfill({json:{objects:members}}));
  await page.route("**/api/sources/current/readiness", route => route.fulfill({json:{metrics:[]}}));
  await page.route("**/api/methods", route => route.fulfill({json:[]}));
});

for (const ref of [value, customer, shipDay]) test(`Cube catalog opens exact member ${ref}`, async ({ page }) => {
  await page.goto(`catalog?ref=${encodeURIComponent(ref)}`);
  const detail = page.getByRole("region", { name:"필드 상세" });
  await expect(detail.getByText(ref, {exact:true})).toBeVisible();
  if (ref === shipDay) await expect(detail.getByText(saleDay, {exact:true})).toHaveCount(0);
  await expect(page.getByRole("link", { name:"데이터 연결 설정" })).toBeVisible();
});

test("unavailable Cube member does not select the first visible field", async ({ page }) => {
  await page.goto(`catalog?ref=${encodeURIComponent(hidden)}`);
  const detail = page.getByRole("region", { name:"필드 상세" });
  await expect(detail.getByRole("status")).toContainText("이 필드를 볼 수 없습니다");
  await expect(detail.getByText(value,{exact:true})).toHaveCount(0);
  await expect(page.getByText("숨김 필드", {exact:true})).toHaveCount(0);
});

test("filtering removes stale field details without losing the exact link", async ({ page }) => {
  await page.goto(`catalog?ref=${encodeURIComponent(customer)}`);
  const detail = page.getByRole("region", { name:"필드 상세" });
  await expect(detail.getByText(customer, { exact:true })).toBeVisible();
  const search = page.getByRole("textbox", { name: "필드 검색" });
  await search.fill("매출");
  await expect(detail).toHaveCount(0);
  await expect(page.getByRole("button", { name: /매출/ })).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`ref=${encodeURIComponent(customer)}$`));
  await search.clear();
  await expect(detail.getByText(customer, { exact:true })).toBeVisible();
});

test("Studio link is separate, optional, and does not contact the external host", async ({ page }) => {
  const studio = "https://studio.example/#/schema";
  const requests: string[] = [];
  page.on("request", request => {
    if (request.url().startsWith("https://studio.example/")) requests.push(request.url());
  });
  await page.route("**/api/sources/current", route => route.fulfill({json:{cube_studio_url:studio}}));
  await page.goto(`catalog?ref=${encodeURIComponent(customer)}`);
  const link = page.getByRole("link", { name:"시맨틱 레이어 열기", exact:true });
  await expect(link).toHaveAttribute("href", studio);
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(link).toHaveAttribute("rel", "noopener noreferrer");
  await expect(page.getByRole("region", {name:"필드 상세"}).getByText(customer, {exact:true})).toBeVisible();
  expect(requests).toEqual([]);

  await page.route("**/api/sources/current", route => route.fulfill({json:{}}));
  await page.reload();
  await expect(page.getByRole("region", {name:"필드 상세"}).getByText(customer, {exact:true})).toBeVisible();
  await expect(link).toHaveCount(0);
});

test("connection settings offers the same shortcut for a local Cube Playground", async ({ page }) => {
  const studio = "http://127.0.0.1:4100/";
  const source = { provider: "cube", instance: "journey", api_url: "http://cube:4000/cubejs-api/v1",
    deployment_mode: "demo", auth_method: "none", service_groups: [],
    environment_overrides: {}, editable: false, cube_studio_url: studio };
  await page.route("**/api/sources/current", route => route.fulfill({ json: source }));
  await page.goto("sources");
  const link = page.getByRole("link", { name: "시맨틱 레이어 열기", exact: true });
  await expect(link).toHaveAttribute("href", studio);
  await expect(link).toHaveAttribute("target", "_blank");

  await page.route("**/api/sources/current", route => route.fulfill({ json: { ...source, deployment_mode: "shared" } }));
  await page.reload();
  await expect(page.getByText(source.api_url, { exact: true })).toBeVisible();
  await expect(link).toHaveCount(0);
});

test("Run result column opens its Cube field and Back returns to the Run", async ({ page }) => {
  await page.route("**/api/runs/cube-links-test", route => route.fulfill({json:{
    id:"cube-links-test", plan:{question:"거래처 지표 보기",scope:{time_dimension:shipDay}},
    caller:{subject:"manager",groups:[]}, shared_with:[], status:"completed", validation:[], created_at:"2026-12-04T00:00:00Z",
    steps:[{step:{id:"step_1",method:"sales.lookup",bindings:{metric:value},params:{}},method:"sales.lookup",
      result:{status:"success",primary:{type:"table",title:"거래처 지표",data:[{new_customer:"C01",date:"2026-11-23"}],columns:[
        {name:"new_customer",role:"dimension",ref:customer},{name:"date",role:"time",ref:shipDay},
      ]},artifacts:[],validation:[],warnings:[],provides:[],provenance:{semantic_refs:[value,customer,shipDay],queries:[]}},
    }],
  }}));
  await page.goto("runs/cube-links-test");
  const column = page.getByRole("columnheader",{name:"기준일"}).getByRole("link");
  await expect(column).toHaveAttribute("href", new RegExp(`/catalog\\?ref=${encodeURIComponent(shipDay)}$`));
  await column.click();
  await expect(page.getByRole("region", {name:"필드 상세"}).getByText(shipDay,{exact:true})).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("columnheader",{name:"거래처코드"})).toBeVisible();
});
