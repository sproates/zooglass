import assert from "node:assert/strict";
import { once } from "node:events";
import test from "node:test";
import { WebSocket } from "ws";
import { startApplicationHost } from "../../src/browser/browser-host.js";
import { startSimulation } from "../../src/demos/vehicle/continuous/simulation.js";

test(
  "the automatic fleet and scripted viewer host refuse operator commands",
  { timeout: 45000 },
  async (t) => {
    const simulation = await startSimulation({ signal: t.signal });
    t.after(() => simulation.close());
    const scripted = await startApplicationHost({
      application: { clientId: "fixture", assets: new Map() },
    });
    t.after(() => scripted.close());
    for (const origin of [simulation.origin, scripted.origin]) {
      const socket = new WebSocket(
        origin.replace("http:", "ws:") + "/operator",
        { origin },
      );
      await assert.rejects(once(socket, "open"), /403/);
    }
  },
);
