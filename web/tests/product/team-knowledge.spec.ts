import { expect, test } from '../fixtures/offline-console';

const source = '---\nname: marketing.review\nversion: 1.0.0\ndescription: Review guide\nquery_execution: true\n---\nCompare periods before explaining the change.';
const caller = { subject: 'oidc:manager', name: 'Manager', role: 'user', space_roles: { marketing: 'manager' } };
const asset = { id: 'guide', space: 'marketing', kind: 'skill', name: 'marketing.review', revision: 4, status: 'published', content: source, created_by: caller.subject, published: { version: '1.0.0', content: source }, releases: [{ version: '1.0.0', content: source }] };
const manifest = { name: asset.name, version: '1.0.0', implementation: 'skill', agent_executable: true, description: 'Review guide', roles: {}, parameters: {} };
const tool = { name: asset.name, title: 'Review guide', implementation: 'skill', origin: 'project', status: 'published', space: 'marketing', scope_name: 'Marketing', version: '1.0.0', published_version: '1.0.0', asset, manifest, permissions: { edit: false, submit: false, review: false, publish: false, audit: true, propose: false } };
const python = { ...tool, name: 'custom.rank', title: 'Rank groups', implementation: 'python', space: null, asset: null, manifest: { ...manifest, name: 'custom.rank', implementation: 'python' } };
const actor = 'oidc:' + 'a'.repeat(256);

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('decision-layer.locale', 'ko'));
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname.replace('/api', '');
    const json = path === '/sources/current' ? { deployment_mode: 'shared', auth_method: 'token' }
      : path === '/project' ? { name: 'Example' }
      : path === '/me' ? caller
      : path === '/tools' ? { tools: [tool, python], management: 'git', proposals: [], scopes: [{ id: null, name: 'Common', manage: false }, { id: 'marketing', name: 'Marketing', manage: false }] }
      : path === '/methods/marketing.review/source' ? { name: tool.name, version: tool.version, implementation: 'skill', content: source, permissions: { edit: false, publish: false }, history: [] }
      : path === '/tool-assets/guide/audit' ? [{ action: 'publish', actor, actor_name: 'Manager', actor_groups: ['marketing-managers'], at: '2026-11-06T00:00:00Z' }] : undefined;
    return route.fulfill(json === undefined ? { status: 404, json: {} } : { json });
  });
});

test('former team links show deployed tools with intuitive names and no authoring workflow', async ({ page }) => {
  await page.goto((process.env.PLAYWRIGHT_UI_PREFIX || '') + '/team');
  await expect(page).toHaveURL(/\/methods$/);
  await expect(page.getByRole('link', { name: '팀 지식', exact: true })).toHaveCount(0);
  await expect(page.getByRole('link', { name: /Review guide.*분석 지침/ })).toBeVisible();
  await expect(page.getByRole('link', { name: /Rank groups.*Python 함수/ })).toBeVisible();
  await expect(page.getByRole('button', { name: '도구 등록', exact: true })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: '검토함', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '도구 개선 제안', exact: true })).toHaveCount(0);
});

test('source and historical versions remain readable after web authoring is removed', async ({ page }) => {
  await page.goto((process.env.PLAYWRIGHT_UI_PREFIX || '') + '/methods/marketing.review?tab=manage');
  await expect(page.getByRole('tab', { name: '관리', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'AI에서 수정', exact: true })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: 'SKILL.md', exact: true })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('tabpanel').getByText('Compare periods before explaining the change.', { exact: true })).toBeVisible();
  await page.getByRole('tab', { name: '버전·이력', exact: true }).click();
  await expect(page.getByText('Manager', { exact: true }).first()).toBeVisible();
  await expect(page.locator('main details')).toHaveCount(0);
  await page.getByRole('button', { name: '기록 상세', exact: true }).click();
  await expect(page.getByRole('dialog', { name: '기록 상세', exact: true })).toContainText(actor);
});
