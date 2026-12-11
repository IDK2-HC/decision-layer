import assert from "node:assert/strict";
import test from "node:test";
import { formatKst } from "../../lib/format-time.ts";

test("KST formatting supports ISO timestamps, epoch seconds and midnight", () => {
  assert.equal(formatKst("2026-12-08T12:16:00Z"), "2026-12-08 21:16 KST");
  assert.equal(formatKst(Date.parse("2026-12-08T12:16:00Z") / 1000), "2026-12-08 21:16 KST");
  assert.equal(formatKst("2026-12-08T15:30:15Z", { seconds: true }), "2026-12-09 00:30:15 KST");
  assert.equal(formatKst("invalid"), "");
  assert.equal(formatKst(null), "");
});
