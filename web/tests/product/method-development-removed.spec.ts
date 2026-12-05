import { expect, test } from '@playwright/test';

test('old review URLs show only deployed tools and do not request development data', async ({page})=>{
  await page.addInitScript(()=>localStorage.setItem('decision-layer.locale','ko'));
  let developmentRequests=0;
  await page.route('**/api/method-development**',r=>{developmentRequests++;return r.fulfill({json:[]});});
  await page.route('**/api/me',r=>r.fulfill({json:{subject:'member'}}));
  await page.route('**/api/tools',r=>r.fulfill({json:{tools:[{name:'team.daily',title:'일별 지표 집중도',version:'1.0.0',implementation:'python',space:null,manifest:null}],scopes:[]}}));
  await page.goto('/methods?view=review');
  await expect(page.getByRole('link',{name:/일별 지표 집중도/})).toBeVisible();
  await expect(page.getByRole('tab',{name:/새 함수 검토/})).toHaveCount(0);
  await expect(page.locator('#method-development')).toHaveCount(0);
  expect(developmentRequests).toBe(0);
});
