import { expect, test } from "../fixtures/offline-console";
import { toolCatalogue } from "../fixtures/tool-catalogue";

const routes = [
  ["/recipes", "/recipes", []],
  ["/runs", "/runs", []],
  ["/methods", "/tools", toolCatalogue([])],
  ["/recipes/loading-test", "/recipes/loading-test", null],
  ["/runs/loading-test", "/runs/loading-test", null],
  ["/methods/loading-test", "/methods/loading-test/source", null],
] as const;

for (const [path, requestPath, data] of routes) {
  test(`shared SVG loading state: ${path}`, async ({ page }, info) => {
    let release!: () => void;
    const pending = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/api/**", async route => {
      const actualPath = new URL(route.request().url()).pathname;
      if (actualPath === `/api${requestPath}`) {
        await pending;
        return route.fulfill(data === null
          ? { status: 404, json: { error: { code: "NOT_FOUND", message: "Test item not found" } } }
          : { json: data });
      }
      if (actualPath === "/api/tools") return route.fulfill({ json: toolCatalogue([]) });
      if (actualPath === "/api/semantic/catalog") return route.fulfill({ json: { objects: [], hierarchies: {} } });
      if (actualPath === "/api/sources/current/readiness") return route.fulfill({ json: { metrics: [] } });
      return route.fulfill({ json: [] });
    });
    try {
      await page.goto(path);
      const loader = page.locator(".dl-loading-state");
      await expect(loader).toBeVisible();
      await expect(loader).toHaveAttribute("role", "status");
      await expect(loader.locator("svg rect")).toHaveCount(8);
      await expect(loader.locator("svg")).toHaveAttribute("aria-hidden", "true");
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: info.outputPath(`${path.replaceAll("/", "-")}-loading.png`) });
      await page.emulateMedia({ reducedMotion: "reduce" });
      await expect(loader.locator("rect").first()).toHaveCSS("animation-name", "none");
      release();
      await expect(loader).toBeHidden();
    } finally {
      release();
    }
  });
}
