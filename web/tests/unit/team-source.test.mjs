import { strict as assert } from 'node:assert';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import ts from 'typescript';
const code = ts.transpileModule(readFileSync(new URL('../../lib/team.ts', import.meta.url), 'utf8'), { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { skillDocument, guideSource, nextGuideVersion } = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));
const draft = '---\nname: team.guide_test\nversion: 1.0.0\ndescription: ""\nquery_execution: true\n---\n';
test('a new guide begins with empty instructions, never frontmatter', () => {
  assert.equal(skillDocument(draft).body, '');
  assert.equal(skillDocument(draft).title, '');
  const title = guideSource(draft, 'title', 'Period "review": one team');
  assert.equal(skillDocument(title).title, 'Period "review": one team');
  assert.equal(skillDocument(title).body, '');
  const complete = guideSource(title, 'body', '1. Confirm the period.\n2. Inspect query evidence.');
  assert.equal(skillDocument(complete).body, '1. Confirm the period.\n2. Inspect query evidence.');
  assert.equal(complete.match(/^---$/gm).length, 2);
});
test('editing instructions preserves authored parameter contracts and source identity', () => {
  const advanced = draft.replace('query_execution: true', 'query_execution: true\nroles: {}\nparameters:\n  segment:\n    type: string');
  const edited = guideSource(advanced, 'body', 'Use the selected segment.');
  assert.match(edited, /roles: \{\}\nparameters:\n  segment:\n    type: string/);
  assert.equal(skillDocument(edited).name, 'team.guide_test');
  assert.equal(skillDocument(nextGuideVersion(edited)).version, '1.0.1');
});
test('multiline descriptions remain intact while editing body and versions', () => {
  const advanced = draft.replace('description: ""', 'description: |\n  Review the metric.\n  Keep evidence.');
  const edited = nextGuideVersion(guideSource(advanced, 'body', '# New instructions'));
  assert.match(edited, /description: \|\n  Review the metric.\n  Keep evidence./);
  assert.equal(skillDocument(edited).body, '# New instructions');
  assert.equal(skillDocument(edited).title, '');
});
