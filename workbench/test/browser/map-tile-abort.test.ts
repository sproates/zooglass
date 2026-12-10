import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { chromium, webkit } from "playwright";

declare global {
  interface Window {
    tileAbortProbe: { aborted: number; zoom: () => void };
  }
}

for (const engine of [chromium, webkit]) {
  test(
    `${engine.name()}: discarded zoom tiles cannot fail a loaded background`,
    { timeout: 30_000 },
    async () => {
      const browser = await engine.launch();
      let release = () => {};
      const held = new Promise<void>((resolve) => {
        release = resolve;
      });
      try {
        const page = await browser.newPage();
        await page.clock.install();
        const files = new Map([
          [
            "/vendor/leaflet/leaflet-src.esm.js",
            new URL(
              "../../node_modules/leaflet/dist/leaflet-src.esm.js",
              import.meta.url,
            ),
          ],
          [
            "/leaflet.css",
            new URL(
              "../../node_modules/leaflet/dist/leaflet.css",
              import.meta.url,
            ),
          ],
          [
            "/map-tiles.js",
            new URL(
              "../../../demos/vehicle-tracker/dist/fleet/map-tiles.js",
              import.meta.url,
            ),
          ],
        ]);
        await page.route("http://map.test/**", async (route) => {
          const url = new URL(route.request().url());
          if (url.pathname === "/") {
            await route.fulfill({
              contentType: "text/html",
              body: `<!doctype html><link rel="stylesheet" href="/leaflet.css">
                <div id="map" style="width:512px;height:512px"></div>
                <p id="map-background-status"></p><button id="retry-map">Retry</button>
                <div id="map-attribution"></div><script type="module">
                import * as L from '/vendor/leaflet/leaflet-src.esm.js';
                import { addMapTiles } from '/map-tiles.js';
                const map = L.map('map').setView([0,0],3);
                addMapTiles(map, {tileUrl:'/tiles/{z}/{x}/{y}.svg',attribution:'Test'});
                window.tileAbortProbe = {aborted:0,zoom:()=>map.setZoom(4, {animate:true})};
                map.eachLayer(layer => layer.on('tileabort', () => window.tileAbortProbe.aborted++));
                </script>`,
            });
          } else if (url.pathname.startsWith("/tiles/")) {
            if (url.pathname.startsWith("/tiles/3/")) await held;
            await route.fulfill({
              contentType: "image/svg+xml",
              body: '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#eee"/></svg>',
            });
          } else {
            const file = files.get(url.pathname);
            assert.ok(file, `unexpected fixture resource ${url.pathname}`);
            await route.fulfill({
              contentType: url.pathname.endsWith(".css")
                ? "text/css"
                : "text/javascript",
              body: await readFile(file),
            });
          }
        });
        await page.goto("http://map.test/", { waitUntil: "domcontentloaded" });
        await page.waitForFunction(() => window.tileAbortProbe !== undefined);
        await page
          .locator('#map-background-status[data-state="loading"]')
          .waitFor();
        await page.evaluate(() => window.tileAbortProbe.zoom());
        await page
          .locator('#map-background-status[data-state="available"]')
          .waitFor();
        assert.ok(await page.evaluate(() => window.tileAbortProbe.aborted > 0));
        // Requests from the abandoned zoom remain held past their real deadline.
        await page.clock.fastForward(10_001);
        assert.equal(
          await page
            .locator("#map-background-status")
            .getAttribute("data-state"),
          "available",
        );
        assert.ok(await page.locator("#retry-map").isDisabled());
      } finally {
        release();
        await browser.close();
      }
    },
  );
}
