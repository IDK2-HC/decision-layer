import { expect, test } from "../fixtures/offline-console";
import type { Run } from "../../lib/api";

test("reopening a saved preview, polling it and signing back in never execute it", async ({ page }) => {
  const now = "2026-12-04T00:00:00Z";
  const heading = "저장된 미리 실행";
  const snapshot: Run = {
    id: "run_saved_preview", title: heading, status: "open", preview: true, created_at: now,
    caller: { subject: "operator", groups: [] }, shared_with: [], steps: [], validation: [],
    running: { kind: "preview", started_at: now },
    plan: { scope: { date_range: ["2026-11-23", "2026-11-29"] } },
  };
  let statusReads = 0;
  let sessionExpired = false;
  let renewals = 0;
  const writes: string[] = [];

  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() !== "GET") {
      writes.push(path);
      return route.fulfill({ status: 405 });
    }
    if (path === "/api/me") return route.fulfill({ json: { subject: "operator", role: "admin" } });
    if (path === "/api/runs") return route.fulfill({ json: [snapshot] });
    if (path === `/api/runs/${snapshot.id}`) {
      statusReads++;
      if (sessionExpired) return route.fulfill({ status: 401, json: { error: { code: "LOGIN_REQUIRED", details: { login_url: "/auth/login" } } } });
      return route.fulfill({ json: snapshot });
    }
    if (path === "/api/semantic/catalog") return route.fulfill({ json: { objects: [] } });
    if (path === "/api/methods") return route.fulfill({ json: [] });
    if (path === "/api/sources/current") return route.fulfill({ json: { deployment_mode: "shared" } });
    return route.fulfill({ status: 404 });
  });
  await page.route("**/auth/login?*", route => {
    sessionExpired = false;
    renewals++;
    const next = new URL(route.request().url()).searchParams.get("next");
    return route.fulfill({ status: 302, headers: { location: next || "/ui/runs" } });
  });

  await page.goto("runs");
  await page.getByRole("link", { name: /저장된 미리 실행/ }).click();
  const title = page.getByRole("heading", { name: heading });
  await expect(title).toBeVisible();
  await expect.poll(() => statusReads).toBeGreaterThanOrEqual(2);
  await page.goBack();
  await expect(page.getByRole("link", { name: /저장된 미리 실행/ })).toBeVisible();
  await page.goForward();
  await expect(title).toBeVisible();
  sessionExpired = true;
  await page.reload();
  await expect.poll(() => renewals).toBeGreaterThan(0);
  await expect(title).toBeVisible();
  expect(writes).toEqual([]);
});
