// Optional local comparison. Run from Workbench with built pages and a prepared service JAR.
import { chromium, firefox, webkit, type Browser } from "playwright";
import { startOrderBrowser } from "../src/demos/orders/browser.js";
import { startSportsBrowser } from "../src/demos/sports/browser.js";

async function measure(browser: Browser, origin: string, delay: number) {
  const page = await browser.newPage();
  try {
    await page.addInitScript((ms) => {
      if (ms) {
        // Only delay outgoing subscriptions. Leave the control channel alone.
        const send = WebSocket.prototype.send;
        WebSocket.prototype.send = function (data) {
          if (
            new URL(this.url).pathname === "/views/live" &&
            typeof data === "string" &&
            JSON.parse(data).action === "subscribe"
          ) {
            setTimeout(() => {
              if (this.readyState === WebSocket.OPEN) {
                send.call(this, data);
              }
            }, ms);
          } else {
            send.call(this, data);
          }
        };
      }
      const observer = new MutationObserver(() => {
        if (
          document.querySelector("#connection")?.textContent ===
          "Receiving live snapshots"
        ) {
          performance.mark("group-ready");
          observer.disconnect();
        }
      });
      observer.observe(document, {
        childList: true,
        characterData: true,
        subtree: true,
      });
    }, delay);
    await page.goto(origin);
    const mark = await page.waitForFunction(
      () => performance.getEntriesByName("group-ready")[0]?.startTime,
      undefined,
      { timeout: 30000 },
    );
    return Math.round(await mark.jsonValue());
  } finally {
    await page.close();
  }
}

for (const engine of [chromium, firefox, webkit]) {
  const browser = await engine.launch();
  try {
    for (const [name, start] of [
      ["Order", startOrderBrowser],
      ["Sports", startSportsBrowser],
    ] as const) {
      const controller = new AbortController();
      const demo = await start({
        signal: controller.signal,
        tickMs: 5000,
        cycles: 1,
      });
      try {
        for (const delay of [0, 50]) {
          const samples = [];
          for (let i = 0; i < 5; i++) {
            samples.push(await measure(browser, demo.origin, delay));
          }
          console.log(
            JSON.stringify({
              name,
              engine: engine.name(),
              version: browser.version(),
              delay,
              samples,
              median: samples.toSorted((a, b) => a - b)[2],
            }),
          );
        }
      } finally {
        controller.abort();
        await demo.close();
      }
    }
  } finally {
    await browser.close();
  }
}
