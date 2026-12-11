import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";

test("Run details use escaped React text nodes", () => {
  const runs = new URL("../../features/runs/", import.meta.url);
  const files = readdirSync(runs, { recursive: true }).filter(name => /\.tsx?$/.test(name)).map(name => new URL(name, runs));
  files.push(new URL("../../app/runs/[id]/page.tsx", import.meta.url));
  for (const file of files) assert.doesNotMatch(readFileSync(file, "utf8"), /dangerouslySetInnerHTML/, file.pathname);
});
