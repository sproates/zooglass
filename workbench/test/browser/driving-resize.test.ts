import assert from "node:assert/strict";
import test from "node:test";
import { chromium, webkit } from "playwright";
import { startSimulation } from "../../src/demos/vehicle/continuous/simulation.js";

declare global {
  interface Window {
    resizeProbe: {
      scheduled: number[];
      ran: number[];
      cancelled: number[];
      hide: "persisted" | "close" | null;
    };
  }
}

for (const engine of [chromium, webkit]) {
  test(
    `${engine.name()}: driving map resize settles and respects page lifetime`,
    { timeout: 60_000 },
    async () => {
      const browser = await engine.launch();
      let simulation: Awaited<ReturnType<typeof startSimulation>> | undefined;
      let releaseTiles = () => {};
      try {
        simulation = await startSimulation({
          tickMs: 100,
          map: {
            tileUrl: "/map-tile.svg?z={z}&x={x}&y={y}",
            attribution: "Test tiles",
          },
        });
        const page = await browser.newPage({
          viewport: { width: 390, height: 1400 },
        });
        page.setDefaultTimeout(10_000);
        const errors: string[] = [];
        page.on("pageerror", (error) => errors.push(error.message));
        // Record frames requested inside ResizeObserver. Pagehide can then land
        // precisely between scheduling an invalidation and running it.
        await page.addInitScript(`(() => {
        const probe = window.resizeProbe = { scheduled: [], ran: [], cancelled: [], hide: null };
        const nativeFrame = window.requestAnimationFrame;
        const nativeCancel = window.cancelAnimationFrame;
        const NativeObserver = window.ResizeObserver;
        let observing = false;
        window.requestAnimationFrame = callback => {
          if (!observing) return nativeFrame.call(window, callback);
          const id = nativeFrame.call(window, time => { probe.ran.push(id); callback(time); });
          probe.scheduled.push(id);
          return id;
        };
        window.cancelAnimationFrame = id => {
          if (probe.scheduled.includes(id)) probe.cancelled.push(id);
          nativeCancel.call(window, id);
        };
        window.ResizeObserver = class extends NativeObserver {
          constructor(callback) {
            super((entries, observer) => {
              observing = true;
              try { callback(entries, observer); } finally { observing = false; }
              if (probe.hide) {
                const persisted = probe.hide === "persisted";
                probe.hide = null;
                window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted }));
              }
            });
          }
        };
      })()`);
        // Start small before Leaflet creates tiles. Shrinking an already large
        // map only marks tiles non-current; their later removal is asynchronous.
        await page.route("**/driving.css", async (route) => {
          const response = await route.fetch();
          await route.fulfill({
            response,
            body: (await response.text()) + "\nfooter { min-height: 650px; }",
          });
        });
        const tileRequests: string[] = [];
        let tileGate = Promise.resolve();
        await page.route("**/map-tile.svg?**", async (route) => {
          tileRequests.push(route.request().url());
          await tileGate;
          await route.fulfill({
            contentType: "image/svg+xml",
            body: '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#e6ebe1"/></svg>',
          });
        });
        await page.goto(simulation.origin);
        await page.waitForFunction(
          () => document.querySelectorAll(".car").length === 6,
        );
        await page
          .locator('#map-background-status[data-state="available"]')
          .waitFor({ state: "attached" });
        await page.waitForFunction(() => {
          const map = document.getElementById("map")!;
          const tiles = [
            ...document.querySelectorAll<HTMLImageElement>("img.leaflet-tile"),
          ];
          return (
            map.clientHeight < 800 &&
            !map.classList.contains("leaflet-zoom-anim") &&
            tiles.length > 0 &&
            new Set(
              tiles.map((tile) => new URL(tile.src).searchParams.get("z")),
            ).size === 1 &&
            tiles.every(
              (tile) =>
                tile.complete &&
                tile.naturalWidth > 0 &&
                getComputedStyle(tile).opacity === "1" &&
                Math.abs(tile.getBoundingClientRect().height - 256) < 0.1,
            )
          );
        });
        const initialTiles = await page
          .locator("img.leaflet-tile")
          .evaluateAll((tiles) => {
            const boxes = tiles.map((tile) => tile.getBoundingClientRect());
            return {
              count: tiles.length,
              height:
                Math.max(...boxes.map((box) => box.bottom)) -
                Math.min(...boxes.map((box) => box.top)),
            };
          });
        tileGate = new Promise((resolve) => {
          releaseTiles = resolve;
        });
        await page.locator("footer").evaluate((element) => {
          element.style.minHeight = "0px";
        });
        // New tiles make the loading notice appear, changing the observed map's
        // height again. Layout changes must happen outside observer delivery.
        await page
          .locator('#map-background-status[data-state="loading"]')
          .waitFor()
          .catch(async (cause) => {
            const state = await page.evaluate(() => ({
              mapHeight: document.getElementById("map")!.clientHeight,
              status: document.getElementById("map-background-status")!.dataset
                .state,
              tiles: [
                ...document.querySelectorAll<HTMLImageElement>(
                  "img.leaflet-tile",
                ),
              ].map((tile) => ({
                url: tile.src,
                complete: tile.complete,
                opacity: getComputedStyle(tile).opacity,
              })),
            }));
            throw new Error(
              `Expanded map did not enter loading state: ${JSON.stringify({ initialTiles, tileRequests, state })}`,
              { cause },
            );
          });
        assert.ok(
          (await page
            .locator("#map")
            .evaluate((element) => element.clientHeight)) > initialTiles.height,
          "expanded map exceeds the initial resident tile footprint",
        );
        releaseTiles();
        await page
          .locator('#map-background-status[data-state="available"]')
          .waitFor({ state: "attached" });
        await page.evaluate(
          () =>
            new Promise((resolve) =>
              requestAnimationFrame(() => requestAnimationFrame(resolve)),
            ),
        );
        assert.deepEqual(errors, []);
        assert.ok(
          await page
            .locator("#map")
            .evaluate((element) => element.clientHeight > 1000),
        );

        // Synthetic lifecycle events cover handlers, not actual browser bfcache.
        // A persisted page retains its map and pending invalidation, then resumes.
        await page.evaluate(() => {
          window.resizeProbe.hide = "persisted";
        });
        await page.locator("footer").evaluate((element) => {
          element.style.minHeight = "650px";
        });
        await page.waitForFunction(() => window.resizeProbe.hide === null);
        await page.evaluate(
          () =>
            new Promise((resolve) =>
              requestAnimationFrame(() => requestAnimationFrame(resolve)),
            ),
        );
        const persisted = await page.evaluate(() => window.resizeProbe);
        assert.ok(persisted.ran.includes(persisted.scheduled.at(-1)));
        await page.evaluate(() =>
          window.dispatchEvent(
            new PageTransitionEvent("pageshow", { persisted: true }),
          ),
        );
        await page
          .locator("#connection")
          .filter({ hasText: "Receiving positions" })
          .waitFor();
        await page.waitForFunction(
          () => document.querySelectorAll(".car:not(.stale)").length === 6,
        );

        // Final teardown cancels pending work before Leaflet removes the map.
        await page.evaluate(() => {
          window.resizeProbe.hide = "close";
        });
        await page.locator("footer").evaluate((element) => {
          element.style.minHeight = "0px";
        });
        await page.waitForFunction(() => window.resizeProbe.hide === null);
        await page.evaluate(
          () =>
            new Promise((resolve) =>
              requestAnimationFrame(() => requestAnimationFrame(resolve)),
            ),
        );
        const closed = await page.evaluate(() => window.resizeProbe);
        const pending = closed.scheduled.at(-1);
        assert.ok(closed.cancelled.includes(pending));
        assert.ok(!closed.ran.includes(pending));
        assert.deepEqual(errors, []);
      } finally {
        releaseTiles();
        try {
          await browser.close();
        } finally {
          await simulation?.close();
        }
      }
    },
  );
}
