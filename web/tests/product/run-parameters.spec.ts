import { expect, test } from "../fixtures/offline-console";

const step = {
  step: { id: "trend", method: "query.trend", bindings: { metric: "cube://local/observations/value" },
    params: { granularity: "month", vs_previous: false } },
  method: "method://query.trend@1.0.0",
  result: { status: "success", primary: null, artifacts: [], warnings: [], validation: [],
    provenance: { method: "method://query.trend@1.0.0", semantic_refs: [], queries: [] } },
  started_at: "2026-10-01T10:00:00Z", finished_at: "2026-10-01T10:00:01Z",
};

const candidateRecipe = { name: "draft", version: "1.0.0", description: "Review the procedure", status: "draft", origin_runs: ["provenance-test"],
  routing: { use_for: [], do_not_use_for: [] }, semantic_scope: { primary_metric: "cube://local/observations/value", related_metrics: [], preferred_dimensions: [], required_filters: [] },
  mode: "pipeline", steps: [step.step], allowed_methods: [], validators: [], limits: { max_steps: 12, max_queries: 30 } };

test.beforeEach(async ({ page }) => {
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [], hierarchies: {} } }));
  await page.route("**/api/methods", route => route.fulfill({ json: [] }));
  await page.route("**/api/me", route => route.fulfill({ json: { subject: "alice" } }));
  await page.route("**/api/runs/*/recipe-candidate?*", route => route.fulfill({ json: { recipe: candidateRecipe, source_run_id: "provenance-test", selected_steps: [0], review_notes: [] } }));
  await page.route("**/api/runs/provenance-test", route => route.fulfill({ json: {
    id: "provenance-test", plan: { question: "지표 값이 왜 변했나?", scope: {} }, steps: [{ ...step,
      parameter_sources: { granularity: "method_default", vs_previous: "recipe" } }],
    caller: { subject: "alice", groups: [] }, shared_with: [], status: "completed", validation: [],
    created_at: "2026-10-01T10:00:00Z",
  } }));
  await page.route("**/api/runs/legacy-test", route => route.fulfill({ json: {
    id: "legacy-test", plan: { scope: {} }, steps: [step],
    caller: { subject: "alice", groups: [] }, shared_with: [], status: "completed", validation: [],
    created_at: "2026-10-01T10:00:00Z",
  } }));
});

test("long Run graphs support focused result navigation and expand on narrow screens", async ({page}) => {
  await page.route("**/api/runs/long-graph", route => route.fulfill({json:{
    id:"long-graph",plan:{question:"여러 방법으로 매출을 조사해줘",scope:{}},
    steps:Array.from({length:6}, (_, index) => ({...step,step:{...step.step,id:`step-${index}`,purpose:`${index + 1}번째 분석 목적`}})),
    caller:{subject:"alice",groups:[]},shared_with:[],status:"completed",validation:[],created_at:"2026-10-05T10:00:00Z",
  }}));
  await page.goto("runs/long-graph");
  const graph = page.getByRole("region", {name:"실행 그래프"});
  const cards = graph.locator('.react-flow__node[data-id^="run:"]');
  await expect(cards).toHaveCount(6);
  await cards.last().press("Enter");
  await expect(page.getByText("6 / 6단계", {exact:true})).toBeVisible();
  await graph.getByRole("button", {name:"크게 보기", exact:true}).click();
  const expanded = page.getByRole("dialog", {name:"실행 그래프"});
  await expect(expanded.getByRole("group", {name:"흐름도 탐색"})).toBeVisible();
  await expanded.getByRole("button", {name:"닫기", exact:true}).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("opening the prefilled editor reads the Run candidate without saving", async ({ page }, info) => {
  const writes: string[] = [];
  page.on("request", request => {
    if (/\/api\/(?:runs\/provenance-test\/recipe|recipes)(?:[/:?]|$)/.test(new URL(request.url()).pathname)
      && request.method() !== "GET") writes.push(request.url());
  });
  await page.route("**/api/runs/provenance-test/recipe", route => {
    return route.fulfill({ status: 410, json: { error: { code: "RETIRED" } } });
  });
  await page.goto("runs/provenance-test");
  const makeRecipe = page.getByRole("link", { name: "이 Run으로 Recipe 만들기" });
  await makeRecipe.scrollIntoViewIfNeeded();
  await expect(makeRecipe).toBeInViewport();
  await page.screenshot({ path: info.outputPath("run-registration.png"), fullPage: true });
  const candidate = page.waitForRequest(request => new URL(request.url()).pathname.endsWith("/recipe-candidate"));
  await makeRecipe.click();
  const request = await candidate;
  expect(request.method()).toBe("GET");
  expect(new URL(request.url()).searchParams.getAll("indices")).toEqual(["0"]);
  await expect(page.getByText("분석 기록에서 가져온 분석 절차")).toBeVisible();
  expect(writes).toEqual([]);
});

test("a calculated validation refusal does not block procedure registration", async ({ page }) => {
  const refused = { ...step, result: { ...step.result, status: "refused",
    primary: { type: "estimate", title: "Comparison", data: { difference: 3 } },
    validation: [{ validator: "comparability", status: "fail", code: "NOT_COMPARABLE", message: "비교 가능한 표본 부족" }] } };
  await page.route("**/api/runs/validation-refusal", route => route.fulfill({ json: {
    id: "validation-refusal", plan: { question: "조건을 맞춰 비교해줘", scope: {} },
    steps: [refused, { ...step, step: { ...step.step, id: "supplement" } }],
    caller: { subject: "alice", groups: [] }, status: "completed", validation: [],
    shared_with: [], created_at: step.started_at,
  } }));
  await page.goto("runs/validation-refusal");
  await expect(page.getByText(/대체 비교 없이 중단합니다/)).toBeVisible();
  await expect(page.getByRole("link", { name: "이 Run으로 Recipe 만들기" })).toHaveAttribute("href", /step=0&step=1$/);
});

test("a refusal before calculation still requires editing", async ({ page }) => {
  await page.route("**/api/runs/incomplete-refusal", route => route.fulfill({ json: {
    id: "incomplete-refusal", plan: { scope: {} },
    steps: [step, { ...step, result: { ...step.result, status: "refused" } }],
    caller: { subject: "alice", groups: [] }, status: "completed", validation: [],
    shared_with: [], created_at: step.started_at,
  } }));
  await page.goto("runs/incomplete-refusal");
  await expect(page.getByRole("link", { name: "이 Run으로 Recipe 만들기" })).toHaveAttribute("href", /step=0$/);
});

test("Run shows applied values and their sources on demand", async ({ page }, info) => {
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [{ ref: "cube://local/observations/value", title: "지표 값", kind: "measure" }], hierarchies: {} } }));
  await page.goto("runs/provenance-test");
  await expect(page.getByRole("heading", { name: "지표 값이 왜 변했나?", exact: true })).toBeVisible();
  await expect(page.getByText("지표 값", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("region", { name: "실행 그래프" }).locator(".react-flow")).toHaveCount(0);
  await expect(page.locator("#run-step-detail")).toBeVisible();
  await expect(page.getByLabel("공유할 사용자 ID")).not.toBeVisible();
  await expect(page.getByRole("tab", { name: "사용한 설정" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("button", { name: "Show 0 executed queries" })).toHaveCount(0);
  await expect(page.getByText("method://query.trend@1.0.0")).not.toBeVisible();
  await page.getByRole("tab", { name: "출처", exact: true }).click();
  await expect(page.getByRole("tabpanel")).toContainText("시간에 따른 변화");
  await expect(page.getByRole("tabpanel")).toContainText("v1.0.0");
  await expect(page.getByText("method://query.trend@1.0.0")).not.toBeVisible();
  await page.getByRole("button", { name: "원본 기록 보기" }).click();
  await expect(page.getByRole("dialog", { name: "원본 분석 기록" })).toContainText("method://query.trend@1.0.0");
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "사용한 설정" }).click();
  await expect(page.getByText("시간 단위")).toBeVisible();
  await expect(page.getByText("월", { exact: true })).toBeVisible();
  await expect(page.getByText("Method 기본값")).toBeVisible();
  await expect(page.getByText("Recipe 설정")).toBeVisible();
  await page.getByRole("button", { name: "분석 기록 작업" }).click();
  await page.getByRole("button", { name: "공유 설정", exact: true }).click();
  await expect(page.getByLabel("공유할 사용자 ID")).toBeVisible();
  await page.screenshot({ path: info.outputPath("run-parameters.png"), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("Run list distinguishes waiting, blocked and running analyses", async ({ page }) => {
  const base = { plan: { scope: {} }, caller: { subject: "alice", groups: [] }, shared_with: [],
    status: "open", validation: [], created_at: "2026-10-01T10:00:00Z" };
  await page.route("**/api/runs?limit=100", route => route.fulfill({ json: [
    { ...base, id: "waiting", steps: [] },
    { ...base, id: "needs-input", steps: [{ ...step, result: { ...step.result, status: "needs_input" } }] },
    { ...base, id: "stopped", steps: [{ ...step, result: { ...step.result, status: "refused" } }] },
    { ...base, id: "running", steps: [], running: { kind: "step", method: "query.trend", started_at: "2026-10-01T10:00:00Z" } },
    { ...base, id: "awaiting-conclusion", steps: [step] },
  ] }));
  await page.goto("/runs");
  const list = page.getByRole("region", { name: "분석 기록 목록" });
  for (const label of ["대기 중", "입력 필요", "중단", "진행 중", "결론 대기"]) await expect(list.getByText(label, { exact: true })).toHaveCount(1);
});

test("an unfinished MCP analysis keeps its graph and hands off completion to the agent", async ({ page }, info) => {
  const question = "어떤 부문과 매장의 수취액이 높고 동료 집단과 어떻게 다른가?";
  const run = { id: "question-analysis", origin: "mcp", status: "open", running: null,
    plan: { question, scope: {} }, validation: [], conclusion: null,
    caller: { subject: "alice", groups: [] }, shared_with: [], created_at: "2026-10-06T10:00:00Z",
    steps: [0, 1, 2].map(index => ({ ...step, step: { ...step.step, id: `step_${index + 1}`, purpose: `${index + 1}번째 질문 확인` } })),
  };
  const mutations: string[] = [];
  page.on("request", request => {
    if (request.method() !== "GET" && request.url().includes("/api/")) mutations.push(request.url());
  });
  await page.route("**/api/runs/question-analysis", route => route.fulfill({ json: run }));
  await page.goto("runs/question-analysis");
  await expect(page.getByRole("heading", { name: question })).toBeVisible();
  await expect(page.getByText("결론 대기", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "실행 그래프" }).locator('.react-flow__node[data-id^="run:"]')).toHaveCount(3);
  const makeRecipe = page.getByRole("link", { name: "이 Run으로 Recipe 만들기" });
  await expect(makeRecipe).toHaveAttribute("href", /step=0&step=1&step=2$/);
  await expect(page.getByRole("textbox", {name:/Conclusion|결론/})).toHaveCount(0);
  const handoff = page.getByRole("region", { name: "AI에서 계속" });
  await expect(handoff.getByRole("button", { name: "Codex", exact: true })).toBeVisible();
  await expect(handoff.getByRole("button", { name: "질문 복사", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "결론 작성" })).toHaveCount(0);
  await expect(page.getByText("결론 대기", { exact: true })).toBeVisible();
  expect(mutations).toEqual([]);
  await page.screenshot({ path: info.outputPath("question-scoped-run.png"), fullPage: true });
});

test("MCP runs are identifiable and filterable without claiming approval", async ({ page }, info) => {
  const base = { plan: { scope: {} }, caller: { subject: "alice", groups: [] }, shared_with: [],
    status: "completed", validation: [], created_at: "2026-10-01T10:00:00Z", steps: [step] };
  await page.route("**/api/runs?limit=100", route => route.fulfill({ json: [
    { ...base, id: "mcp-example", origin: "mcp" }, { ...base, id: "web-example", origin: "web" },
  ] }));
  await page.route("**/api/runs/mcp-example", route => route.fulfill({ json: { ...base, id: "mcp-example", origin: "mcp" } }));
  await page.goto("/runs");
  await page.getByRole("combobox", { name: "실행 출처" }).selectOption("mcp");
  const list = page.getByRole("region", { name: "분석 기록 목록" });
  await expect(list.getByRole("link")).toHaveCount(1);
  await expect(list).toContainText("MCP 실행");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath("mcp-run-list.png"), fullPage: true });
  await list.getByRole("link").click();
  await expect(page.locator('header[aria-label="질문과 실행 정보"]').getByText("MCP 실행", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "이 Run으로 Recipe 만들기" })).toBeVisible();
});

test("old Runs do not invent parameter provenance", async ({ page }) => {
  await page.goto("runs/legacy-test");
  await page.getByRole("tab", { name: "사용한 설정" }).click();
  await expect(page.getByText("출처 기록 없음")).toHaveCount(2);
});

for (const method of ["query.drilldown", "query.trend", "query.peer_comparison", "causal.cem", "community.new_method"]) {
  test(`legacy conclusions use the shared result view for ${method}`, async ({ page }) => {
    const original = "복잡한 이전 결론 원문 · 여러 수치와 설정이 나열되어 있음";
    await page.route("**/api/runs/any-analysis", route => route.fulfill({ json: {
      id: "any-analysis", origin: "mcp", plan: { question: "이 지표를 확인해줘", scope: {} },
      steps: [{ ...step, step: { ...step.step, method }, result: { ...step.result, primary: { type: "table", title: "다른 도메인의 측정 결과", data: [] } } }],
      summary: original, conclusion: { source: "execution", answer: "Execution summary", findings: [], limitations: [] },
      caller: { subject: "alice", groups: [] }, shared_with: [], status: "completed", validation: [], created_at: "2026-10-05T10:00:00Z",
    } }));
    await page.goto("runs/any-analysis");
    const answer = page.getByRole("region", { name: "분석 답변" });
    await expect(answer).toContainText("단계별 결과 요약");
    await expect(answer).toContainText("다른 도메인의 측정 결과");
    await expect(answer.getByText(original, { exact: true })).not.toBeVisible();
    await answer.getByRole("button", { name: "기존 결론 원문 보기" }).click();
    await expect(page.getByRole("dialog", { name: "기존 결론 원문" })).toContainText(original);
    await page.getByRole("dialog").getByRole("button", { name: "닫기" }).click();
    await answer.getByRole("button", { name: /1단계/ }).click();
    await expect(page.getByRole("region", { name: "결과 요약" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}

test("structured answers link to evidence and distinguish product from model", async ({ page }, info) => {
  await page.route("**/api/runs/structured", route => route.fulfill({ json: {
    id: "structured", origin: "mcp", plan: { question: "조건을 맞춰도 차이가 있나?", scope: {} },
    steps: [{ ...step, author: { client_name: "Example Client", client_version: "2.0", client_source: "protocol", model_id: "example-model", model_source: "client_reported" },
      result: { ...step.result, primary: { type: "estimate", data: { metric: "cube://local/observations/value", target: { label: "A" }, comparison: { label: "B" }, raw: { target: 10, comparison: 12, difference: -2 }, matched: { target: 11, comparison: 12, difference: -1 } } },
        artifacts: [{ type: "balance", title: "비교 표본", data: { target_retention: 0.968, target_units: 100 } }],
        validation: [{ validator: "comparability", status: "pass", code: "OK", message: "비교 조건 충족" }] } }],
    conclusion: { answer: "조건을 맞춘 뒤에도 차이가 남았습니다.", findings: [{ text: "대상 집단의 값이 더 낮았습니다.", step_indices: [0] }], limitations: ["관찰 비교이며 원인으로 단정할 수 없습니다."] },
    summary: "복잡한 이전 형식 요약", conclusion_author: { client_name: "Example Client", model_id: "example-model", model_source: "client_reported" },
    caller: { subject: "alice", groups: [] }, shared_with: [], status: "completed", validation: [], created_at: "2026-10-05T10:00:00Z",
  } }));
  await page.goto("runs/structured");
  const answer = page.getByRole("region", { name: "분석 답변" });
  await expect(answer).toContainText("조건을 맞춘 뒤에도 차이가 남았습니다.");
  await expect(answer).not.toContainText("복잡한 이전 형식 요약");
  await expect(answer).toContainText("AI 작성");
  await answer.getByRole("button", { name: /1단계/ }).click();
  await expect(page.getByRole("cell", { name: "조건 맞춤 전", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "조건 맞춤 후", exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "검증·추가 결과 1개" }).click();
  await expect(page.getByRole("tabpanel")).toContainText("비교 조건 충족");
  await expect(page.getByRole("tabpanel")).toContainText("96.8%");
  await page.getByRole("tab", { name: "출처", exact: true }).click();
  await expect(page.getByRole("tabpanel")).toContainText("Example Client");
  await expect(page.getByRole("tabpanel")).toContainText("example-model");
  await expect(page.getByRole("tabpanel")).toContainText("클라이언트 자기보고");
  await expect(page.locator("details[open]")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath("structured-answer-sources.png"), fullPage: true });
});

test("missing catalog names do not expose semantic URIs in the result", async ({ page }) => {
  await page.route("**/api/runs/unknown-title", route => route.fulfill({ json: {
    id: "unknown-title", plan: { scope: { time_dimension: "cube://local/dim_customer/count" } },
    steps: [{ ...step, result: { ...step.result,
      primary: { type: "summary", title: "결과", data: { metric: "cube://local/dim_customer/count" } },
      provenance: { ...step.result.provenance, semantic_refs: ["cube://local/dim_customer/count"] } } }],
    caller: { subject: "alice", groups: [] }, shared_with: [], status: "completed", validation: [], created_at: "2026-10-01T10:00:00Z",
  } }));
  await page.goto("runs/unknown-title");
  await expect(page.getByRole("tabpanel").getByText("dim_customer.count", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "사용한 설정" }).click();
  await expect(page.getByRole("tabpanel").getByText("dim_customer.count", { exact: true })).toBeVisible();
  await expect(page.getByText("cube://local/dim_customer/count", { exact: true })).not.toBeVisible();
  await page.getByRole("tab", { name: "출처", exact: true }).click();
  await expect(page.getByText("cube://local/dim_customer/count", { exact: true })).not.toBeVisible();
  await page.getByRole("button", { name: "원본 기록 보기" }).click();
  await expect(page.getByRole("dialog", { name: "원본 분석 기록" })).toContainText("cube://local/dim_customer/count");
});

test("a one-period trend leads with the answer and keeps audit details folded", async ({ page }, info) => {
  const metric = "cube://local/observations/value";
  const count = "cube://local/observations/count";
  await page.route("**/api/semantic/catalog", route => route.fulfill({ json: { objects: [
    { ref: metric, title: "지표 합계", kind: "measure" }, { ref: count, title: "관측 건수", kind: "measure" },
  ], hierarchies: {} } }));
  await page.route("**/api/runs/readable-trend", route => route.fulfill({ json: {
    id: "readable-trend", origin: "mcp", plan: { question: "6월 지표 값은 얼마인가?", scope: { date_range: ["2026-06-01", "2026-06-30"] } },
    steps: [{ ...step, step: { ...step.step, bindings: { metric } }, result: { ...step.result,
      primary: { type: "time_series", title: "amount over time", data: { metric, units: { [metric]: count },
        rows: [{ period: "2026-06-01", [metric]: 860160000, [`${metric}#units`]: 384 }] } },
      artifacts: [{ type: "table", title: "largest period-over-period move per series", data: [] }],
      validation: [{ validator: "non_empty", status: "pass", code: "OK", message: "periods: 1 rows" },
        { validator: "freshness", status: "warning", code: "DATA_STALE", message: "Data only reaches June 4", details: { latest: "2026-06-04", end: "2026-06-30" } }],
      provenance: { ...step.result.provenance, semantic_refs: [metric], queries: [{ native_query: { measures: ["observations.value"] }, rows: 1, elapsed_ms: 4 }] } } }],
    caller: { subject: "alice", groups: [] }, shared_with: [], status: "completed", validation: [], created_at: "2026-10-01T10:00:00Z",
  } }));
  await page.goto("runs/readable-trend");
  await expect(page.getByRole("heading", { name: "6월 지표 값은 얼마인가?" })).toBeVisible();
  await expect(page.getByText("지표 합계", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("860,160,000").first()).toBeVisible();
  await expect(page.locator("details[open]")).toHaveCount(0);
  await expect(page.getByRole("columnheader", { name: "관측 건수" })).toBeVisible();
  await expect(page.getByText("기간이 하나뿐이라 증가·감소 추이는 판단할 수 없습니다.")).toBeVisible();
  await expect(page.getByRole("region", { name: "확인이 필요한 항목" }).getByText("데이터는 2026-06-04까지 있습니다. 2026-06-30까지의 결과는 불완전할 수 있습니다.")).toBeVisible();
  await expect(page.getByText("periods: 1 rows")).not.toBeVisible();
  await expect(page.getByText("largest period-over-period move per series")).toHaveCount(0);
  await expect(page.getByText(metric, { exact: true })).not.toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath("readable-trend.png"), fullPage: true });
});

test("Run graph selects recorded steps without implying a dependency", async ({ page }, info) => {
  await page.route("**/api/runs/graph-test", route => route.fulfill({ json: {
    id: "graph-test", plan: { scope: {} }, steps: [step, { ...step,
      step: { id: "breakdown", method: "query.drilldown", bindings: {}, params: {} },
      result: { ...step.result, primary: { type: "table", title: "두 번째 결과", data: { rows: [] } },
        artifacts: [{ type: "table", title: "추가 비교", data: [{ group: "A", count: 42 }] }] } }],
    caller: { subject: "alice", groups: [] }, shared_with: [], status: "completed", validation: [], created_at: "2026-10-01T10:00:00Z",
  } }));
  await page.goto("runs/graph-test");
  const graph = page.getByRole("region", {name:"실행 그래프"});
  const first = graph.locator('.react-flow__node[data-id="run:0"]');
  const second = graph.locator('.react-flow__node[data-id="run:1"]');
  await expect(first).toBeVisible();
  await expect(graph.locator(".react-flow__edge-path")).toHaveCount(0);
  await second.click();
  await expect(page.locator('[class*="runStepDetail"]')).toContainText("두 번째 결과");
  await page.getByRole("tab", {name:"검증·추가 결과 1개"}).click();
  await expect(page.getByRole("tabpanel")).toContainText("추가 비교");
  await expect(page.getByRole("tabpanel")).toContainText("42");
  await first.click();
  await expect(page.getByRole("region", { name: "결과 요약" })).toHaveCount(0);
  await expect(page.locator("#run-step-detail")).toContainText("1 / 2단계");
  await page.screenshot({ path: info.outputPath("run-graph.png"), fullPage: true });
});

test("Run graph only connects leaves to the conclusion and keeps intermediate evidence badges", async ({ page }) => {
  const ordered = [{ ...step.step, id: "first" },
    { ...step.step, id: "second", uses: ["first"] },
    { ...step.step, id: "third", uses: ["second"] },
    { ...step.step, id: "independent" }];
  await page.route("**/api/runs/conclusion-graph", route => route.fulfill({ json: {
    id: "conclusion-graph", plan: { scope: {} }, recipe_snapshot: { ...candidateRecipe, steps: ordered },
    steps: ordered.map(item => ({ ...step, step: item })),
    conclusion: { source: "agent", answer: "검토 완료", limitations: [], findings: [{ text: "앞 단계의 확인 결과", step_indices: [0, 1] }] },
    caller: { subject: "alice", groups: [] }, shared_with: [], status: "completed", validation: [], created_at: step.started_at,
  } }));
  await page.goto("runs/conclusion-graph");
  const graph = page.getByRole("region", { name: "실행 그래프" });
  const resultEdges = graph.locator('.react-flow__edge[data-id$=">result"]');
  await expect(resultEdges).toHaveCount(2);
  for (const index of [2, 3]) {
    await expect(graph.locator(`.react-flow__edge[data-id="run:${index}>result"]`)).toHaveCount(1);
  }
  for (const index of [0, 1]) {
    await expect(graph.locator(`.react-flow__edge[data-id="run:${index}>result"]`)).toHaveCount(0);
    await expect(graph.locator(`.react-flow__node[data-id="run:${index}"]`).getByText("결론 근거", { exact: true })).toBeVisible();
  }
});

test("successful Run steps can be reviewed in the Recipe editor", async ({ page }) => {
  await page.route("**/api/runs/promotion-test", route => route.fulfill({ json: {
    id: "promotion-test", plan: { scope: {} }, steps: [step, { ...step, step: { ...step.step, id: "second" } }],
    caller: { subject: "alice", groups: [] }, shared_with: [], status: "completed", validation: [], created_at: "2026-10-01T10:00:00Z",
  } }));
  await page.route("**/api/runs/promotion-test/recipe-candidate?*", route => route.fulfill({ json: {
    recipe: { name: "analysis-test", version: "1.0.0", status: "draft", description: "반품률 변화",
      origin_runs: ["promotion-test"], mode: "pipeline", routing: { use_for: [], do_not_use_for: [] },
      semantic_scope: { primary_metric: "cube://local/observations/value", related_metrics: [], preferred_dimensions: [], required_filters: [] },
      steps: [{ id: "step_1", method: "query.trend", bindings: { metric: "cube://local/observations/value" }, params: {} }],
      allowed_methods: [], validators: [], limits: { max_steps: 12, max_queries: 30 } },
    source_run_id: "promotion-test", selected_steps: [0], review_notes: [],
  } }));
  await page.route("**/api/sources/current/readiness", route => route.fulfill({ json: { metrics: [] } }));
  await page.goto("runs/promotion-test");
  await page.getByRole("link", { name: "이 Run으로 Recipe 만들기" }).click();
  await expect(page).toHaveURL(/\/recipes\/new\?from_run=promotion-test&step=0&step=1/);
  await expect(page.getByText("분석 기록에서 가져온 분석 절차")).toBeVisible();
  await expect(page.getByRole("link", { name: /원본 실행 보기/ })).toHaveAttribute("href", /\/runs\/promotion-test$/);
});
