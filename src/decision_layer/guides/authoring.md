# Author a Method and Recipe

Every Method has a `SKILL.md` describing the procedure, the evidence it needs, what it returns, and when to stop.

| Use | Good fit | Recorded evidence |
| --- | --- | --- |
| `SKILL.md` | Adaptive Cube queries, candidate selection, branching and evidence-led summaries | Actual queries and the reason for each recorded choice |
| `Python + SKILL.md` | Fixed rankings, rates, contributions, statistical tests and policy thresholds | Exact Python source and SHA-256, input contract and result |

## Check an authoring proposal before saving

If the connected MCP server lists `check_authoring`, include the complete unpublished Method sources, the proposed Recipe and its active base version in one request. The server checks visible catalog definitions and compiles the proposed steps in a temporary registry. This reads catalog metadata without importing Python, querying business data, making a Run, or saving anything. Treat syntax and contract checks as separate from sample execution.

Show the returned Markdown once: flow, step summary table, and the final question. Request `format: text` for a client without Mermaid. If a decision is missing or the proposal is blocked, resolve the reported issue before making another check. Do not ask to save.

After the user confirms the flow, use `phase: before_save` on the exact copy. Show its contents only when requested, using `source` and `expected_review_sha256` from that check. On explicit approval, call the normal `save_method` tools in `publication_order` using the checked definition and catalog evidence. Then call `save_recipe` with the exact checked Recipe, active base, `expected_plan_fingerprint`, and `catalog_review` when returned. For Python set `reviewed: true` only when approved. Each publication is immutable. After a timeout or partial success recheck the same bundle, leave entries reported as published in place, and resume with the remaining entries. Recheck and obtain approval again if the review digest changed. Execute a sample only when separately authorized.

If the tool is absent, use the existing registered-Method flow. The Web editor can check a Recipe with installed Methods, and the older MCP version can save an approved Method or Recipe via their ordinary tools. It cannot check unpublished Methods and a Recipe together.

## Discover and clarify

If the target team, purpose or inputs are unclear, use `get_my_permissions` to check the caller's accessible Spaces. Ask two or three plain-language questions about the comparison, inputs, period and expected result. Use `find_recipes`, `list_methods` and `get_method` to check reuse before designing.

Reuse an installed Method for a lookup, filter or period comparison it already supports. Compose a Recipe when the work connects existing Methods. Use Cube or an installed Python Method for numerical results. Parameterize dates and groups. Python receives governed inputs and runs without direct database or network access.

## Required Cube fields

Read `get_semantic_catalog` before authoring. Verify every required measure, dimension, date field and join. If a definition is missing, stop and list the field, target Cube, proposed definition and business reason. Avoid substitute metrics, invented references and guessed SQL. Give a copyable request to the semantic model maintainer with the target Cube, missing definition and business reason. Recheck the catalog before resuming authoring.

## Python Method

Managed Methods accept plain Python through save_method with `authoring: plain` and the guide in `skill_markdown`. The single-table path supplies a DataFrame with a `value` measure and an optional `group` dimension. The function may have scalar options with defaults.

```python
def analyze(data, descending=True):
    """Rank the observed values and preserve ties."""
    return data.assign(rank=data["value"].rank(method="min", ascending=not descending))
```

Use a number, dictionary, DataFrame, or list of row dictionaries as the result. Declare governed input tables in `SKILL.md` frontmatter under `data_inputs`, keyed by their `analyze` argument names. Python receives the authorized data and options in an isolated worker.

### Review input sources and contracts

For each step show catalog input and earlier-step input separately. Identify explicit `@Cube.field` mentions, bound fields, query tables, period and date members. Mark a required value with no verified binding as needing a connection. An explicitly declared run input is decided at execution. For a verified handoff give the producing step, output and receiving parameter. Filter values narrow a new governed query. A table port passes the producer's recorded rows in the same execution. Ask for an unresolved mapping before running.

On a new Method, an optional `input_contract` with `version: 1` and `source: catalog` on a role specifies a business `concept`, `unit` and `reason`. Match the provider's explicitly declared member metadata, such as the quantity concept and kg. Use `allowed_refs` and explain each fixed-reference requirement with `fixed_reason` when the analysis depends on an exact definition. Declare a `data_inputs` contract with `grain`, `keys`, `reason` and optional `time_granularity`. For a recorded table, declare a required `result_inputs` parameter with `type: table`, its `result_port`, and a `source: result` contract specifying keys, grain and each column's semantic requirements. Show these declarations with the full source in the technical review. If the catalog cannot verify a requirement, ask for the missing definition.

## Skill Method

Describe what to query, compare, and pass on in `SKILL.md`. A query needs an execution plan that binds available measures, dimensions and scope. Interpretations and meeting summaries can cite completed steps. A guide is not itself evidence that a query or statistical check ran.

For a standalone Method, check the complete `SKILL.md`, the Python source if applicable, and its analytical assumptions. Show the checked copy name and scope by default. Open its exact source only on request. Wait for approval of that copy before registering with `save_method`.

## Recipe

Write each step's purpose with exact `@cube.member` references. State which earlier result it uses and which reads inherit its filter. For example, use the selected product only to identify its part, then compare the entire part in two periods under the same shared scope.

### Trial with existing Methods

Show the flow, a short summary of the period, filters and outputs, then ask
whether to test this scope or change it. Test a confirmed pipeline of
registered Methods with `preview_recipe(draft=recipe, scope=scope)`. Supply
the confirmed start and end dates and the relevant inputs and filters.
The trial compiles the draft and records a Run without saving the Recipe
or registering temporary Methods. For a standalone installed Method,
use the normal `start_analysis` and `run_step` flow on the confirmed scope.
A saved Recipe trial uses `preview_recipe(name, version, scope)` with its exact version.

Follow the same Run until it settles. Continue waiting Skills with
`run_skill_query` and `finish_skill_step`. Read `get_run` when the Run is
still computing or to get its recorded scope and checks. For a fully successful
draft trial, show the result table and end the same reply with the tool's
`next.question`. For a failure, unfinished step, warning or partial result,
identify the step and what to change before retesting. Keep completed evidence
visible and state which steps did not finish.

Example final question after the trial table

> 이 분석을 저장할까요, 아니면 조건을 바꿔 다시 시험할까요?

After separate explicit approval of that tested draft, call
`save_recipe` for its first version with
`trial={"run_id": run_id, "scope": scope_from_get_run}`. Copy the recorded
scope, including its dates, inputs and filters. The server links the
successful trial in Recipe history without another Run. Changes to the
draft, its dependencies or its scope require a new trial before linking
evidence from it.

### Flow review for new Methods

Show which Recipes and Methods can be reused, why new Methods are needed,
and why they use Skill or Python. Ask the user to confirm the analysis
flow before writing new Methods. Then present the complete source and ask
separately whether to save it and its Recipe when the required mappings
are confirmed. If the user explicitly asks
to save and execute in the same reply, show the eventual table in the
execution result. Keep trial requests and save requests distinct.

Pass the verified references as `required_semantic_refs` with either save. Set `method.reviewed=true` only for the exact approved Python source. The server compiles and activates an immutable Recipe version or returns step diagnostics. Pass the active `base_version` when updating a Recipe and the current `method.base_version` when revising a Method.

### Graph view for reviews and saved Recipes

Before showing a draft, check each required step output-to-input mapping.
If any required mapping is unresolved, replace the graph with a short
numbered list using the same step IDs, with no arrows or vertical lines.
Describe only explicit links. Explain what is holding up the review, ask
only for the missing mapping, and hold the save approval question.

For a wired draft or a saved Recipe, prefer Mermaid when the client is known
to render it. In Codex or Claude terminals, use a vertical Markdown `text`
graph with the same step IDs, explicit links and conditions.
Show the draft or saved status, period, thresholds and outputs.
In either format, use business names for metrics, inputs, steps and outputs,
short step IDs, and a readable label for each value passed between steps.
Use the same terms in a numbered list and the summary. Show exact `@Cube`
references, Method versions and input/output keys in a separate technical
review area, including the full references required when saving new Methods.
Draw links only for confirmed output-to-input mappings or declared
conditions. Leave independent steps unconnected, including separate current
and previous period totals. Connect each total to a comparison when it has
a confirmed input there. Step numbers, visual order and similar names
provide no connection evidence.
Keep the graph when only period or threshold values are unresolved and
list those values separately outside it. Give each key item one line.

#### Flow review example

This draft has an explicit handoff. The period is still open.

```text
초안 · 상품 선택과 지역별 비교
[pick] 매출 상위 상품 선택
  v 선택 상품 -> 비교 대상
[compare] 선택 상품의 지역별 매출 비교
출력 · 선택 상품의 지역별 매출
```

- 핵심 · 기존 상품 선택을 재사용하고 지역별 매출 조회를 추가합니다.
- 미정 값 · 분석 기간

이 분석 흐름을 확인할까요?

Draw a branch only for a declared condition. Use ASCII connectors without
aligning Korean text in columns. If the graph would wrap on a narrow screen,
replace it with a numbered list using the same step IDs. For the example above:

1. `pick` · 상품별 매출에서 상품 선택.
2. `compare` · `pick`에서 받은 상품의 지역별 매출을 비교.

Keep the open period outside this list as well.

#### Draft waiting for a required mapping

At either review, use the numbered list when the draft has a required
mapping to confirm. In this example, only the comparison input has an
explicit source.

1. `contribution` · 제품코드별 출고 기여도를 계산합니다.
2. `compare` · `contribution`에서 받은 상위 제품의 주간 출고를 비교합니다.
3. `inventory` · WMS 품목별 재고를 대조합니다.

대기 사유 · 재고 대조에 필요한 출고 제품코드와 WMS 품목코드의 대응이 미확정입니다.

출고 제품코드와 WMS 품목코드의 대응표나 확인된 연결 키를 알려주시겠어요?

#### Save review

When the new Method sources and required mappings are ready, show the graph
and key items first. When the user requests source, open a separate review area and
show the full proposed `SKILL.md`, all of `method.py` and its analytical
assumptions when applicable, and the exact `@Cube` references and connections
between steps. Use an expandable area where the client supports it or a
labeled section in terminals. End that reply with a direct request for
explicit approval to save.

검토한 원본과 분석 절차를 저장할까요?

#### Saved Recipe example

For a single saved Recipe, read the caller-visible `get_recipe` response and
show the returned version and status. Use `compiled_plan.handoffs` when
non-null, including `[]`. If absent or null, use returned legacy `handoffs`
or explicit structured bindings that reference a source step. Never execute
a Run just to explain the Recipe.

The returned handoff connects `pick` to `compare`. In the technical review
the returned keys are `selected_group` and `product_filter`. The default
graph describes that same handoff in business terms.

```text
저장 v1.0.0 · 실행 시 기간 입력
[pick] 매출 상위 상품 선택
  v 선택 상품 -> 비교 대상
[compare] 선택 상품의 지역별 매출 비교
출력 · 선택 상품의 지역별 매출
```

If compiled handoffs are empty, draw the steps without connectors even if
the legacy field has a link.

```text
저장 v1.0.0 · 실행 시 기간 입력
[total] 기간별 매출 집계
[regions] 지역별 매출 집계
출력 · 기간별 매출과 지역별 집계
```

연결 · 컴파일된 handoffs 없음

End a saved Recipe explanation with the next action, such as opening the
saved Recipe in the Web UI. For a general list, retain names, short purposes
and types.

## Sample QA and revisions

After an ordinary first save or a revision, confirm the period and execute
one sample QA Run using `preview_recipe` or `start_analysis`. A first save
with verified draft-trial evidence already records its QA Run. Complete
interactive Skills with `run_skill_query` and `finish_skill_step`. Finish
open analysis Runs with `complete_run` when their steps are done and verify
the recorded evidence using `get_run`.

If a comparison fails because of its date rule, show the failed step, its
actual dates and the corrected rule with the proposed dates. For other
errors or warnings, inspect the failing step with `get_run`. Read recorded
Skill query details with `get_skill_query` and compiled SQL in the Web Run
query panel as needed. Show the exact change, including any Method source
diff, and ask explicitly whether to save a new version. Retest the approved
revision on the confirmed scope. Show the earlier failure and the new
result with their versions and Run links.

Return clickable links under the public Web origin for saved Methods (`/ui/methods/<name>`), the Recipe graph (`/ui/recipes/<name>`) and the QA Run (`/ui/runs/<run_id>`).
