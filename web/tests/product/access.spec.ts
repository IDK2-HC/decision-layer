import { expect, test } from "../fixtures/offline-console";

const marketing = { id: "marketing-scope", name: "Marketing", revision: 1, updated_at: "2026-11-06T00:00:00Z", updated_by: "oidc:operator", bindings: [{ group: "marketing-members", role: "member" }, { group: "marketing-managers", role: "manager" }] };
const caller = { subject: "oidc:operator", name: "Operator", role: "admin", authentication: "login", groups: ["example-admins"], idp_groups: ["example-admins"], space_roles: {} };

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("decision-layer.locale", "en"));
});

test("operator explicitly edits group roles, previews user access and checks own data access", async ({ page }, info) => {
  let saved = structuredClone(marketing);
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/**", async route => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace("/api", "");
    if (path === "/sources/current") return route.fulfill({ json: { deployment_mode: "shared", auth_method: "token" } });
    if (path === "/me") return route.fulfill({ json: caller });
    if (path === "/admin/directory/status") return route.fulfill({ json: { configured: true, platform_admin: true, cube_groups_mode: "identity", membership_source: "authentik_live" } });
    if (path === "/me/permissions") return route.fulfill({ json: { caller, spaces: [], membership_source: "authentik_live" } });
    if (path === "/spaces") return route.fulfill({ json: [saved] });
    if (path === "/admin/directory/groups") return route.fulfill({ json: { results: [{ name: "campaign-reviewers" }], page: 1, count: 1, has_next: false } });
    if (path === "/spaces/marketing-scope" && route.request().method() === "PUT") {
      const body = route.request().postDataJSON();
      expect(body.bindings).toContainEqual({ group: "campaign-reviewers", role: "manager" });
      expect(body.revision).toBe(1);
      saved = { ...saved, ...body, revision: 2 };
      return route.fulfill({ json: saved });
    }
    if (path === "/admin/directory/users") return route.fulfill({ json: { results: [{ id: 2, username: "minji", name: "Minji", active: true }], page: 1, count: 1, has_next: false } });
    if (path === "/admin/permissions/users/2") return route.fulfill({ json: { mode: "preview", user: { id: 2, username: "minji", name: "Minji" }, login_allowed: true, cube_groups: ["marketing-members"], checked_at: "2026-11-06T00:00:00Z", spaces: [{ space_id: saved.id, space_name: saved.name, role: "member", read: true, manage: false, matched_groups: ["marketing-members"] }] } });
    if (path === "/me/permissions:test-cube") return route.fulfill({ json: { visible_objects: 7 } });
    return route.fulfill({ status: 404, json: {} });
  });
  await page.goto((process.env.PLAYWRIGHT_UI_PREFIX || "") + "/access");
  await expect(page.getByRole("heading", { name: "Teams and access" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Team", exact: true })).toHaveValue(marketing.id);
  await expect(page.getByLabel("Find authentik group")).toHaveCount(0);
  await page.getByRole("button", { name: "Edit permissions" }).click();
  await page.getByRole("button", { name: "Connect group", exact: true }).click();
  await page.getByLabel("Find authentik group").fill("campaign");
  await page.locator("form").filter({ has: page.getByLabel("Find authentik group") }).getByRole("button", { name: "Search" }).click();
  await page.getByRole("button", { name: "campaign-reviewers", exact: true }).click();
  await page.getByLabel("Role for campaign-reviewers").selectOption("manager");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("status")).toHaveText("Team permissions saved.");
  await page.getByRole("tab", { name: "User access", exact: true }).click();
  await page.getByLabel("Find authentik user").fill("minji");
  await page.locator("form").filter({ has: page.getByLabel("Find authentik user") }).getByRole("button", { name: "Search" }).click();
  await page.getByRole("button", { name: /Minji.*minji/ }).click();
  await expect(page.getByText("Can analyze", { exact: true })).toBeVisible();
  await expect(page.getByText("DL sign-in allowed", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "My account", exact: true }).click();
  await page.getByRole("button", { name: "Check data access" }).click();
  await expect(page.getByRole("status")).toHaveText("7 available resources");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(errors).toEqual([]);
  await page.screenshot({ path: info.outputPath("space-permissions.png"), fullPage: true });
});

test("member reads team roles without edit or directory controls", async ({ page }) => {
  const member = { ...caller, subject: "oidc:minji", role: "user", name: "Minji", groups: ["marketing-members"], idp_groups: ["marketing-members"], space_roles: { [marketing.id]: "member" } };
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname.replace("/api", "");
    if (path === "/sources/current") return route.fulfill({ json: { deployment_mode: "shared", auth_method: "token" } });
    if (path === "/project") return route.fulfill({ json: { name: "DL test" } });
    if (path === "/me") return route.fulfill({ json: member });
    if (path === "/admin/directory/status") return route.fulfill({ json: { configured: true, platform_admin: false } });
    if (path === "/me/permissions") return route.fulfill({ json: { caller: member, spaces: [], membership_source: "authentik_live" } });
    if (path === "/spaces") return route.fulfill({ json: [marketing] });
    if (path.endsWith("/permissions:check")) return route.fulfill({ status: 403, json: { error: { code: "SPACE_ACCESS_DENIED", message: "Space manager permission is required." } } });
    throw new Error("Unexpected member request: " + path);
  });
  await page.goto((process.env.PLAYWRIGHT_UI_PREFIX || "") + "/access");
  await expect(page.getByRole("combobox", { name: "Team", exact: true })).toHaveValue(marketing.id);
  await expect(page.getByRole("button", { name: "Create team" })).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "User access" })).toHaveCount(0);
  await expect(page.getByLabel("Find authentik group")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Edit permissions" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "View members" })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
