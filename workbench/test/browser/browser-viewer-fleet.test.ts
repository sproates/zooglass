import assert from "node:assert/strict";
import test from "node:test";
import { chromium, firefox, webkit, type WebSocketRoute } from "playwright";
import { fleetAssets } from "../../src/demos/vehicle/fleet-assets.js";
import { viewerPage } from "./support/viewer-page.js";

const first = { viewId: "fleet-state", entityId: "car-17" };
const journey = { viewId: "received-journey", entityId: "car-17" };
const second = { viewId: "fleet-state", entityId: "car-28" };
const a = { sequence: 1, latitude: 36.1408, longitude: -5.3536 };
const b = { sequence: 2, latitude: 36.1412, longitude: -5.3532 };

function update(pair: typeof first, version: number, data: object) {
  return JSON.stringify({
    type: "view-update",
    ...pair,
    version,
    data,
    provenance: {},
    publicationSequences: {},
    status: {
      publication: version ? "ready" : "waiting",
      missingFields: [],
      missingRequiredFields: [],
      fields: {},
      inputs: {},
    },
  });
}

for (const engine of [chromium, firefox, webkit]) {
  test(
    `${engine.name()}: Fleet markers and journey recover independently`,
    { timeout: 30000 },
    async (t) => {
      const browser = await engine.launch();
      t.after(() => browser.close());
      const page = await browser.newPage();
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      page.on("console", (message) => {
        if (message.type() === "error") errors.push(message.text());
      });
      const assets = new Map([
        ...(await viewerPage("fleet")),
        ...(await fleetAssets()),
      ]);
      await page.route("**/*", (route) => {
        const asset = assets.get(new URL(route.request().url()).pathname);
        if (!asset) return route.fulfill({ status: 404 });
        const [contentType, body] = asset;
        return route.fulfill({ contentType, body });
      });

      // Hold each baseline until the test has inspected the visible map.
      const requests: { socket: WebSocketRoute; message: string }[] = [];
      await page.routeWebSocket("**/views/live", (socket) => {
        socket.onMessage((message) =>
          requests.push({ socket, message: String(message) }),
        );
      });
      async function acknowledge(pair: typeof first) {
        await t.waitFor(() => assert.ok(requests.length > 0), {
          timeout: 5000,
        });
        const { socket, message } = requests.shift()!;
        assert.deepEqual(JSON.parse(message), { action: "subscribe", ...pair });
        socket.send(
          JSON.stringify({
            type: "subscribed",
            ...pair,
            recovery: "freshSnapshot",
          }),
        );
        return socket;
      }

      await page.goto("http://fleet.test/");
      const marker = (id: string, saved: boolean) =>
        page.locator(
          `.vehicle-map-marker[data-entity-id="${id}"]${saved ? ".retained" : ":not(.retained)"}`,
        );
      const status = page.locator("#map-status");
      const routeLength = () =>
        page
          .locator(".fleet-received-route")
          .evaluate((path) => (path as SVGPathElement).getTotalLength());
      const initial = await acknowledge(first);
      initial.send(update(first, 4, { position: a }));
      assert.equal(await acknowledge(journey), initial);
      initial.send(update(journey, 5, { positions: [a, b] }));
      assert.equal(await acknowledge(second), initial);
      initial.send(update(second, 6, { position: b }));
      await marker("car-17", false).waitFor();
      await marker("car-28", false).waitFor();
      await status.filter({ hasText: "2 received positions" }).waitFor();

      const originalLength = await routeLength();
      assert.ok(originalLength > 0);
      await initial.close({ code: 1001 });
      const next = await acknowledge(first);
      assert.notEqual(next, initial);
      await marker("car-17", true).waitFor();
      await marker("car-28", true).waitFor();
      await status.filter({ hasText: "Last received" }).waitFor();

      next.send(update(first, 0, {}));
      assert.equal(await acknowledge(journey), next);
      await page
        .locator('[data-entity-id="car-17"].vehicle-map-marker')
        .waitFor({ state: "detached" });
      assert.equal(await marker("car-28", true).count(), 1);
      assert.match(await status.innerText(), /Last received/);
      assert.equal(await routeLength(), originalLength);

      next.send(update(journey, 0, {}));
      assert.equal(await acknowledge(second), next);
      await status.filter({ hasText: "empty snapshot" }).waitFor();
      assert.equal(await routeLength(), 0);
      next.send(update(first, 1, { position: b }));
      await marker("car-17", false).waitFor();
      assert.equal(await marker("car-28", true).count(), 1);
      next.send(update(second, 1, { position: a }));
      await marker("car-28", false).waitFor();
      assert.equal(await page.locator(".vehicle-map-marker").count(), 2);
      assert.deepEqual(errors, []);
    },
  );
}
