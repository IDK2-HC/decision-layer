import { test as base } from "@playwright/test";

/** Serve static UI locally; each test must supply its own in-memory API responses. */
export const test = base.extend<{ offlineConsole: void }>({
  offlineConsole: [async ({ context, baseURL }, use) => {
    if (!baseURL) throw new Error("Set the loopback URL of the fixture console.");
    const origin = new URL(baseURL).origin;
    if (!["localhost", "127.0.0.1", "[::1]"].includes(new URL(baseURL).hostname)) {
      throw new Error("Offline fixtures require a loopback-only console.");
    }
    await context.route("**/*", route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) return route.abort("blockedbyclient");
      if (/(^|\/)api(\/|$)/.test(url.pathname)) {
        return route.fulfill({ status: 404, json: { error: "No synthetic response registered for this route." } });
      }
      return route.continue();
    });
    await use();
  }, { auto: true }],
});

export { expect } from "@playwright/test";
export type { Page } from "@playwright/test";
