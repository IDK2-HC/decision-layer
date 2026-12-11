import assert from "node:assert/strict";
import test from "node:test";
import { parseInline, parseQuestion } from "../../lib/question-format.ts";

test("question formatting splits a paragraph and three Markdown bullets", () => {
  const parsed = parseQuestion("Compare **two** products\r\n\r\n- Period 2026-11-23 \\~ 2026-11-29\r\n- Metric `sales`\r\n- Link `<RUN_ID>`");
  assert.deepEqual(parsed.map(block => block.t), ["p", "ul"]);
  assert.deepEqual(parsed[0].lines[0][1], { t: "strong", v: [{ t: "text", v: "two" }] });
  assert.equal(parsed[1].items.length, 3);
  assert.equal(parsed[1].items[0][0].v, "Period 2026-11-23 ~ 2026-11-29");
  assert.deepEqual(parsed[1].items[2][1], { t: "code", v: "<RUN_ID>" });
});

test("HTML, unmatched delimiters and javascript links remain text", () => {
  assert.deepEqual(parseInline("<img src=x onerror=alert(1)> javascript:alert(1) unmatched `"), [
    { t: "text", v: "<img src=x onerror=alert(1)> javascript:alert(1) unmatched `" },
  ]);
  assert.deepEqual(parseQuestion("1. `\\~`\n2. Example")[0], {
    t: "ol", items: [[{ t: "code", v: "\\~" }], [{ t: "text", v: "Example" }]],
  });
});
