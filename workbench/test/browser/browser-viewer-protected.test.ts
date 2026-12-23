import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import { join, resolve } from "node:path";
import test from "node:test";
import { chromium } from "playwright";
import { protectedService } from "./support/protected-service.js";

declare global {
  interface Window {
    admit(endpoint: string): void;
    latePaint(): void;
  }
}

async function assets() {
  const files = new Map<string, readonly [string, Buffer]>();
  files.set("/", [
    "text/html",
    await readFile(new URL("./support/protected-viewer.html", import.meta.url)),
  ]);
  const root = resolve("../clients/browser/dist");
  for (const file of await readdir(root, { recursive: true })) {
    if (file.endsWith(".js")) {
      files.set("/" + file.replaceAll("\\", "/"), [
        "text/javascript",
        await readFile(join(root, file)),
      ]);
    }
  }
  return files;
}

test(
  "protected viewer clears rendered and hidden data and requires new admission",
  { timeout: 90000 },
  async (t) => {
    const service = await protectedService(t, { assets: await assets() });
    const browser = await chromium.launch();
    t.after(() => browser.close());
    // Only the generated certificate in this local test context is exempt from trust checks.
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(service.origin);
    const output = page.locator("output");
    const selection = page.locator("#selection");
    const status = page.locator("#status");
    async function admit(credential: string) {
      await context.addCookies([
        {
          name: "session",
          value: credential,
          url: service.origin,
          secure: true,
          httpOnly: true,
          sameSite: "Strict",
        },
      ]);
      await page.evaluate(
        (endpoint) => window.admit(endpoint),
        service.viewerUrl,
      );
    }
    async function cleared() {
      await page.evaluate(() => window.latePaint());
      assert.equal(await output.textContent(), "");
      assert.equal(await selection.inputValue(), "");
    }

    await service.publish(42);
    await admit("viewer");
    await output.filter({ hasText: "42" }).waitFor();
    assert.equal(await selection.inputValue(), "car-17");
    service.interrupt();
    await status.filter({ hasText: "stopped" }).waitFor();
    await cleared();

    service.restore();
    await service.publish(43);
    await admit("denied");
    await status.filter({ hasText: "stopped accessDenied" }).waitFor();
    await cleared();
    await admit("healthy");
    await output.filter({ hasText: "43" }).waitFor();
    assert.ok(
      service.decisions.some(
        (d) => d.credential === "healthy" && d.entityId === "car-17",
      ),
    );
    // Exercise an observed suspension separately from page-cache navigation.
    await page.evaluate(() => {
      Object.defineProperty(document, "hidden", {
        configurable: true,
        value: true,
      });
      document.dispatchEvent(new Event("visibilitychange"));
      Reflect.deleteProperty(document, "hidden");
      document.dispatchEvent(new Event("visibilitychange"));
    });
    assert.equal(await status.textContent(), "disposed");
    await cleared();
    await admit("healthy");
    await output.filter({ hasText: "43" }).waitFor();
    await page.evaluate(() =>
      window.dispatchEvent(
        new PageTransitionEvent("pagehide", { persisted: true }),
      ),
    );
    assert.equal(await status.textContent(), "disposed");
    await cleared();
    assert.deepEqual(errors, []);
  },
);
