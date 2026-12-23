import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { join, resolve, sep } from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";
import { promisify } from "node:util";
import { chromium } from "playwright";
import { startZooGlassSession } from "../../src/service/zooglass-session.js";

test(
  "a plain page imports the browser client and follows the orders example",
  { timeout: 90000 },
  async (t) => {
    const examples = resolve("../zooglass/docs/examples/configuration");
    const root = pathToFileURL(resolve("../clients/browser/dist") + sep);
    const service = await startZooGlassSession({
      runtimeConfigurationPath: join(examples, "orders-memory.json"),
      javaOptions: [`-Dspring.web.resources.static-locations=${root}`],
    });
    t.after(() => service.close());
    const browser = await chromium.launch();
    t.after(() => browser.close());
    const page = await browser.newPage();
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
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
    await page.getByRole("button", { name: "Disconnect" }).click();
    assert.equal(await status.textContent(), "disposed");
    assert.equal(await page.locator("dd").count(), 0);
    assert.deepEqual(errors, []);
  },
);
