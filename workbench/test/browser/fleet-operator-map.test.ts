import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import {
  chromium,
  webkit,
  firefox,
  type BrowserType,
  type Page,
} from "playwright";
import { interactiveMapConfiguration } from "../../src/demos/vehicle/fleet-assets.js";
import { startOperatorSession } from "../../src/demos/vehicle/operator/session.js";

const local = interactiveMapConfiguration({ ZOOGLASS_MAP_TILE_URL: "local" });
const car = '.car[data-entity-id="car-2"]';

async function session(t: TestContext) {
  const stop = new AbortController();
  const run = await startOperatorSession(
    AbortSignal.any([t.signal, stop.signal]),
    local,
  );
  const done = run.done.catch((error) => {
    if (!stop.signal.aborted) {
      throw error;
    }
  });
  t.after(async () => {
    stop.abort();
    await done;
  });
  return run.origin;
}

async function screen(t: TestContext, engine: BrowserType, width: number) {
  const browser = await engine.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({
    viewport: { width, height: 820 },
    hasTouch: width < 500,
  });
  page.setDefaultTimeout(15000);
  const errors: Error[] = [];
  page.on("pageerror", (error) => errors.push(error));
  t.after(() => assert.deepEqual(errors, []));
  return page;
}

async function live(page: Page) {
  await page.waitForSelector('#connection[data-live="true"]');
  assert.equal(await page.locator(".car").count(), 6);
}
test(
  "operator compares real receipt limits, restores silent feeds and releases a late report without rollback",
  { timeout: 90000 },
  async (t) => {
    const origin = await session(t);
    const page = await screen(t, chromium, 1280);
    const observed: number[] = [];
    page.on("websocket", (socket) => {
      if (socket.url().includes("/views/live/")) {
        socket.on("framereceived", ({ payload }) => {
          const event = JSON.parse(String(payload));
          if (
            event.entityId === "car-2" &&
            event.viewId === "fleet-3s" &&
            event.data?.position
          ) {
            observed.push(event.data.position.sequence);
          }
        });
      }
    });
    await page.goto(origin);
    await live(page);
    await page.locator("#cars button").nth(1).press("Enter");
    await page.locator('[data-interval="6"]').press("Enter");
    await page.waitForSelector('[data-interval="6"][aria-pressed=true]');
    assert.equal(
      await page.evaluate(() =>
        document.activeElement?.getAttribute("data-interval"),
      ),
      "6",
    );
    await page.waitForFunction(
      (car) => {
        return (
          document.querySelector(car)?.classList.contains("stale") &&
          document.querySelector("#long")?.textContent === "Fresh" &&
          document.querySelector("#short-id")?.textContent ===
            document.querySelector("#long-id")?.textContent
        );
      },
      car,
      { timeout: 25000 },
    );

    await page.locator('[data-limit="10"]').click();
    await page.waitForSelector(car + "[data-state=Fresh]");
    await page.locator("[data-interval=silent]").click();
    await page.waitForSelector("[data-interval=silent][aria-pressed=true]");
    await page.waitForSelector(car + ".stale", { timeout: 25000 });
    assert.equal(await page.locator("#short").innerText(), "Stale");
    const before = Number(
      await page.locator(car).getAttribute("data-sequence"),
    );
    await page.locator("#restore").click();
    await page.waitForSelector(car + "[data-state=Fresh]");
    assert.ok(
      Number(await page.locator(car).getAttribute("data-sequence")) > before,
    );
    await page.locator("#delay").click();
    await page.getByText(/Simulator holding report/).waitFor();
    assert.ok(await page.locator("#restore").isDisabled());
    await page.getByText(/Simulator sent report/).waitFor();
    const [held, after] = (await page.locator("#last-release").innerText())
      .match(/\d+/g)!
      .map(Number);
    assert.equal(after, held + 4);
    await page.waitForFunction(
      ({ car, after }) =>
        Number(document.querySelector(car)?.getAttribute("data-sequence")) >
          after &&
        ["#short-id", "#long-id"].every(
          (id) =>
            Number(document.querySelector(id)?.textContent?.split(" ")[1]) >
            after,
        ),
      { car, after },
    );
    assert.ok(observed.some((n) => n > after));
    assert.ok(!observed.includes(held));
    assert.deepEqual(
      observed,
      [...observed].sort((a, b) => a - b),
    );
  },
);

test(
  "narrow touch and desktop keyboard layouts stay usable with missing tiles and recovery",
  { timeout: 60000 },
  async (t) => {
    const origin = await session(t);
    for (const [engine, width] of [
      [webkit, 390],
      [firefox, 1000],
    ] as const) {
      await t.test(engine.name(), async (child) => {
        const page = await screen(child, engine, width);
        await page.route("**/map-tile.svg", (route) => route.abort());
        await page.goto(origin);
        await live(page);
        await page.locator("#retry-map").waitFor();
        const tab = page.locator("#cars button").nth(1);
        if (width < 500) {
          await tab.tap();
        } else {
          await tab.press("Space");
        }
        await page.waitForSelector(car + ".selected");
        await page.locator("#toggle").click();
        assert.ok(await page.locator("#panel").isHidden());
        await page.locator("#cars button").first().click();
        await page.waitForSelector("#panel");
        assert.equal(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          true,
        );
        await page.unroute("**/map-tile.svg");
        await page.locator("#retry-map").click();
        await page.waitForSelector(
          '#map-background-status[data-state="available"]',
          { state: "attached" },
        );
        await live(page);
      });
    }
  },
);

test(
  "operator reconnects independently, disables changes on loss and never replays commands",
  { timeout: 60000 },
  async (t) => {
    const origin = await session(t);
    const page = await screen(t, chromium, 1000);
    await page.addInitScript(`const Native=window.WebSocket;
    window.channels={};window.commands=0;
    window.WebSocket=class extends Native{
      constructor(url,...args){
        super(url,...args);
        this.channel=url.endsWith("/operator")?"control":"data";
        window.channels[this.channel]=this;
        if(window.blocked===this.channel)this.addEventListener("open",()=>this.close());
      }
      send(message){if(this.channel==="control")window.commands++;super.send(message);}
    };`);
    await page.goto(origin);
    await live(page);
    await page.locator("[data-interval=silent]").click();
    await page.waitForSelector("[data-interval=silent][aria-pressed=true]");
    for (const channel of ["control", "data"]) {
      await page.evaluate(
        `window.blocked="${channel}";window.channels.${channel}.close()`,
      );
      await page.waitForSelector("#restore[aria-disabled=true]");
      if (channel === "control") {
        await page.getByText(/Controls disconnected/).waitFor();
        await live(page);
      } else {
        await page.waitForSelector(".car[data-state=Disconnected]");
      }
      await page.evaluate("window.blocked=null");
      await page.waitForSelector("#restore[aria-disabled=false]");
      await live(page);
      assert.equal(await page.evaluate("window.commands"), 1);
      assert.equal(
        await page
          .locator("[data-interval=silent]")
          .getAttribute("aria-pressed"),
        "true",
      );
    }
  },
);

test(
  "startup gates prevent commands and a new run forces a clean page",
  { timeout: 45000 },
  async (t) => {
    const origin = await session(t);
    const page = await screen(t, chromium, 390);
    const paths: string[] = [];
    page.on("websocket", (socket) =>
      paths.push(new URL(socket.url()).pathname),
    );
    await page.route("**/driving/panel.js", (route) => route.abort());
    await page.goto(origin);
    await page.getByText(/could not start/).waitFor();
    assert.equal(paths.length, 0);
    await page.unroute("**/driving/panel.js");
    await page.addInitScript(`
    const Native=window.WebSocket;
    window.WebSocket=class extends Native{
      constructor(url,...args){
        super(url,...args);
        if(url.endsWith("/operator"))window.controller=this;
      }
    };`);
    await page.reload();
    await live(page);
    const reloaded = page.waitForEvent("load");
    await page.evaluate(`window.controller.dispatchEvent(new MessageEvent("message", {
    data:JSON.stringify({runId:"new-run",revision:0,feeds:Array.from({length:6},(_,i)=>({carId:"car-"+(i+1),interval:1}))})
  }))`);
    await reloaded;
    await live(page);
    assert.ok(!paths.includes("/views/live/new-run"));
    assert.equal(paths.filter((path) => path === "/operator").length, 2);
  },
);

test(
  "a change in the same frame as selection targets the newly selected car",
  { timeout: 30000 },
  async (t) => {
    const origin = await session(t);
    const page = await screen(t, chromium, 1000);
    const targets: string[] = [];
    page.on("websocket", (socket) => {
      if (socket.url().endsWith("/operator")) {
        socket.on("framesent", ({ payload }) =>
          targets.push(JSON.parse(String(payload)).carId),
        );
      }
    });
    await page.goto(origin);
    await live(page);
    await page.evaluate(() => {
      document.querySelectorAll<HTMLButtonElement>("#cars button")[1].click();
      document
        .querySelector<HTMLButtonElement>("[data-interval=silent]")!
        .click();
    });
    await page.locator("#cars button[data-changed=true]").waitFor();
    assert.deepEqual(targets, ["car-2"]);
    assert.equal(
      await page.locator("#cars button").nth(1).getAttribute("data-changed"),
      "true",
    );
  },
);

test(
  "a competing reservation and later broadcasts preserve local rejection and release evidence",
  { timeout: 30000 },
  async (t) => {
    const origin = await session(t);
    const page = await screen(t, chromium, 1000);
    // Replay the two server replies together, independent of the browser paint cadence.
    await page.addInitScript(`const Native=window.WebSocket;
    window.WebSocket=class extends Native{
      constructor(url,...args){
        super(url,...args);
        if(url.endsWith("/operator")){
          this.addEventListener("message",event=>{
            const state=JSON.parse(event.data);
            state.feeds[0].released={report:2,after:6};
            const change={kind:"set",carId:"car-1",interval:6};
            const deliver=snapshot=>this.dispatchEvent(new MessageEvent("message",{data:JSON.stringify(snapshot)}));
            window.rejectChange=()=>deliver({...state,revision:1,rejected:"stale",pending:change,effectiveTick:12});
            window.applyWinner=()=>{
              state.feeds[0].interval=6;
              deliver({...state,revision:1});
            };
          },{once:true});
        }
      }
    };`);
    await page.goto(origin);
    await live(page);
    await page.evaluate("window.rejectChange()");
    await page.getByText(/pending for tick 12/).waitFor();
    const declined = page.getByText(/Change declined/);
    assert.ok(await declined.isVisible());
    await page.evaluate("window.applyWinner()");
    await page.waitForSelector('[data-interval="6"][aria-pressed=true]');
    assert.ok(await declined.isVisible());
    assert.ok(
      await page
        .getByText(/Simulator sent report 2 after report 6/)
        .isVisible(),
    );
    await page.locator("#cars button").nth(1).click();
    await page.locator("#name").getByText("Car 2").waitFor();
    assert.ok(!(await page.getByText(/Simulator sent report/).isVisible()));
  },
);

test(
  "rapid retry clicks start only one new recovery cycle",
  { timeout: 45000 },
  async (t) => {
    const origin = await session(t);
    const page = await screen(t, chromium, 900);
    await page.addInitScript(`const Native=window.WebSocket;
    window.WebSocket=class extends Native{
      constructor(url,...args){
        super(url.includes("/views/live/")&&!window.allowData?url+"/offline":url,...args);
      }
    };`);
    await page.goto(origin);
    await page.locator("#retry-views").waitFor({ timeout: 30000 });
    await page.evaluate(
      `window.allowData=true;document.querySelector("#retry-views").click();document.querySelector("#retry-views").click()`,
    );
    await live(page);
  },
);
