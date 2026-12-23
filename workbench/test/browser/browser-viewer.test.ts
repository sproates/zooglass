import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { join, resolve, sep } from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";
import { promisify } from "node:util";
import { chromium, firefox, webkit } from "playwright";
import { startZooGlassSession } from "../../src/service/zooglass-session.js";

for (const engine of [chromium, firefox, webkit]) {
  test(
    `${engine.name()}: a plain page imports the browser client and follows the orders example`,
    { timeout: 90000 },
    async (t) => {
      const examples = resolve("../zooglass/docs/examples/configuration");
      const root = pathToFileURL(resolve("../clients/browser/dist") + sep);
      const service = await startZooGlassSession({
        runtimeConfigurationPath: join(examples, "orders-memory.json"),
        javaOptions: [`-Dspring.web.resources.static-locations=${root}`],
      });
      t.after(() => service.close());
      const browser = await engine.launch();
      t.after(() => browser.close());
      const page = await browser.newPage();
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.addInitScript(() => {
        const sockets: WebSocket[] = [];
        Object.assign(window, { sockets });
        window.WebSocket = class extends WebSocket {
          constructor(url: string | URL) {
            super(url);
            sockets.push(this);
          }
        };
      });
      await page.goto(new URL("/index.html", service.baseUrl).href);
      const status = page.getByRole("status");
      await status.filter({ hasText: "open · waiting" }).waitFor();
      await promisify(execFile)(
        process.execPath,
        [join(examples, "run-example.mjs"), "orders", service.baseUrl],
        { timeout: 20000 },
      );
      await status.filter({ hasText: "open · ready" }).waitFor();
      await page
        .getByText("delivered · courier-primary", { exact: false })
        .waitFor();
      const socketCount = () =>
        page.evaluate(() => Reflect.get(window, "sockets").length);
      assert.equal(await socketCount(), 1);
      await page.evaluate(() => Reflect.get(window, "sockets")[0].close());
      await page.waitForFunction(
        () => Reflect.get(window, "sockets").length === 2,
      );
      await status.filter({ hasText: "open · ready" }).waitFor();
      await page.evaluate(() => {
        window.dispatchEvent(
          new PageTransitionEvent("pagehide", { persisted: true }),
        );
      });
      assert.equal(await page.locator("dd").count(), 0);
      await page.evaluate(() => {
        window.dispatchEvent(
          new PageTransitionEvent("pageshow", { persisted: true }),
        );
        window.dispatchEvent(
          new PageTransitionEvent("pageshow", { persisted: true }),
        );
      });
      await status.filter({ hasText: "open · ready" }).waitFor();
      assert.equal(await socketCount(), 3);
      // Actual navigation may reload the page or restore it from the page cache.
      await page.evaluate(() => {
        window.addEventListener(
          "pagehide",
          () => {
            sessionStorage.setItem(
              "remaining",
              String(document.querySelectorAll("dd").length),
            );
          },
          { once: true },
        );
      });
      await page.goto(
        new URL("/browser/zooglass-browser.js", service.baseUrl).href,
      );
      await page.goBack();
      await status.filter({ hasText: "open · ready" }).waitFor();
      assert.equal(
        await page.evaluate(() => sessionStorage.getItem("remaining")),
        "0",
      );
      await page.getByRole("button", { name: "Disconnect" }).click();
      assert.equal(await status.textContent(), "disposed");
      assert.equal(await page.locator("dd").count(), 0);
      assert.deepEqual(errors, []);
    },
  );
}
