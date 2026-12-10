import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { chromium, type Browser } from "playwright";
import { startOrderBrowser } from "../../src/demos/orders/browser.js";
import { isolatedReleaseService } from "./candidate-service.js";

test("Order browser honours the explicitly selected service directory", async () => {
  const directory = await mkdtemp(join(tmpdir(), "order-service-selection-"));
  let unexpected: Awaited<ReturnType<typeof startOrderBrowser>> | undefined;
  try {
    await assert.rejects(
      async () => {
        unexpected = await startOrderBrowser({
          serviceDirectory: directory,
          signal: AbortSignal.timeout(2000),
        });
      },
      (error: unknown) => {
        assert.ok(error instanceof Error);
        assert.ok(
          error.message.includes(join(directory, "target/zooglass.jar")),
          error.message,
        );
        return true;
      },
    );
  } finally {
    await unexpected?.close();
    await rm(directory, { recursive: true, force: true });
  }
});

test(
  "extracted release JAR drives real Order Chromium baseline and live DOM updates",
  { timeout: 60000 },
  async (t) => {
    const candidate = await isolatedReleaseService();
    const controller = new AbortController();
    const signal = AbortSignal.any([
      controller.signal,
      AbortSignal.timeout(45000),
    ]);
    let browser: Browser | undefined;
    let demo: Awaited<ReturnType<typeof startOrderBrowser>> | undefined;
    let release = () => {};
    let target = 0;
    let reached = () => {};
    const initialCheckpoint = new Promise<void>((resolve) => {
      reached = resolve;
    });
    const advanceTo = (tick: number) =>
      new Promise<void>((resolve) => {
        target = tick;
        reached = resolve;
        release();
      });
    try {
      demo = await startOrderBrowser({
        serviceDirectory: candidate.serviceDirectory,
        requireOrderlyShutdown: true,
        tickMs: 15,
        cycles: 1,
        signal,
        async onStep(step) {
          if (step.tick !== target || signal.aborted) return;
          await new Promise<void>((resolve) => {
            release = resolve;
            signal.addEventListener("abort", () => resolve(), {
              once: true,
            });
            reached();
          });
        },
      });
      const checkpoint = (waiting: Promise<void>) =>
        Promise.race([
          waiting,
          demo!.done.then(() => {
            throw new Error(
              "Order producer ended before its expected checkpoint",
            );
          }),
        ]);
      await checkpoint(initialCheckpoint);
      browser = await chromium.launch({
        executablePath: chromium.executablePath(),
      });
      t.diagnostic(`Chromium ${browser.version()}`);
      const page = await browser.newPage({
        viewport: { width: 1440, height: 1000 },
      });
      page.setDefaultTimeout(10000);
      page.setDefaultNavigationTimeout(10000);
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.goto(demo.origin);
      await page.waitForFunction(
        () =>
          document.getElementById("connection")?.textContent ===
          "Receiving live snapshots",
      );
      assert.equal(await page.locator("#orders .order-row").count(), 6);
      await page.locator('[data-view="tracking"]').click();
      assert.match(
        await page.locator("#tracking").innerText(),
        /Waiting for tracking information/,
      );
      await checkpoint(advanceTo(5));
      await page.waitForFunction(
        () =>
          document.querySelector('#tracking [data-field="inventory"] span')
            ?.textContent === "Reserved",
      );
      await page.locator('[data-view="operations"]').click();
      await page.waitForFunction(
        () =>
          document.querySelector(
            '#orders [data-order="order-1"] [data-field="inventory"] span',
          )?.textContent === "Reserved",
      );
      await checkpoint(advanceTo(34));
      await page.waitForFunction(
        () =>
          document.querySelector(
            '#orders [data-order="order-1"] [data-field="delivery"] span',
          )?.textContent === "Delivered",
      );
      assert.deepEqual(
        errors,
        [],
        "Shipped Order application must render without page errors",
      );
      await candidate.verify();
    } finally {
      controller.abort();
      try {
        await browser?.close();
      } finally {
        try {
          await demo?.close();
        } finally {
          await candidate.close();
        }
      }
    }
  },
);
