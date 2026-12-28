import assert from "node:assert/strict";
import test from "node:test";
import { setTimeout as wait } from "node:timers/promises";
import { loadCars } from "../src/demos/vehicle/continuous/journeys.js";
import { operatorConfiguration } from "../src/demos/vehicle/operator/configuration.js";
import { fleetReporting } from "../src/demos/vehicle/operator/reporting.js";
import { closeClient, connectClient } from "../src/execution/sockets.js";
import { publishAndCheckReceipt } from "../src/execution/publication-receipt.js";
import { startZooGlassSession } from "../src/service/zooglass-session.js";

test(
  "two live policies expire independently and a held position cannot renew either",
  { timeout: 60000 },
  async (t) => {
    const cars = await loadCars();
    const configuration = operatorConfiguration();
    assert.deepEqual(
      configuration.views.map((view) => view.fields.position.freshness),
      [
        { mode: "receiptAge", staleAfterMillis: 3000 },
        { mode: "receiptAge", staleAfterMillis: 10000 },
      ],
    );
    const service = await startZooGlassSession({
      configuration,
      signal: t.signal,
    });
    const { baseUrl, signal } = service;
    const sockets = new Map<string, WebSocket>();
    t.after(async () => {
      try {
        await Promise.allSettled(
          [...sockets.values()].map((socket) => closeClient(socket)),
        );
      } finally {
        await service.close();
      }
    });
    for (const car of cars) {
      sockets.set(
        car.id,
        await connectClient(
          baseUrl.replace("http:", "ws:") + "/events",
          signal,
          false,
        ),
      );
    }
    async function read(view: string) {
      const response = await fetch(baseUrl + "/views/" + view + "/car-1", {
        signal,
      });
      assert.equal(response.status, 200);
      const snapshot = await response.json();
      return {
        position: snapshot.data.position,
        sequences: snapshot.publicationSequences.position,
        received: snapshot.status.fields.position.receivedAtMillis,
        freshness: snapshot.status.fields.position.freshness,
      };
    }
    const pair = () => Promise.all([read("fleet-3s"), read("fleet-10s")]);
    let checkedRelease = false;
    const fleet = fleetReporting(cars, async (event) => {
      const socket = sockets.get(event.entityId)!;
      if (event.entityId === "car-1" && event.publicationSequence === 3) {
        const before = await pair();
        for (const view of before) {
          assert.equal(view.position.sequence, 8);
          assert.deepEqual(view.sequences, [7]);
          assert.ok(Number.isSafeInteger(view.received));
        }
        // Ensure a receipt-time reset would be visible even on fast machines.
        await wait(20, undefined, { signal });
        await publishAndCheckReceipt(socket, event, signal);
        const after = await pair();
        for (const [index, view] of after.entries()) {
          assert.deepEqual(view.position, before[index].position);
          assert.deepEqual(view.sequences, before[index].sequences);
          assert.equal(view.received, before[index].received);
        }
        checkedRelease = true;
      } else {
        await publishAndCheckReceipt(socket, event, signal);
      }
    });
    await fleet.step();
    const initial = await pair();
    assert.deepEqual(
      initial.map((view) => view.freshness),
      ["fresh", "fresh"],
    );
    assert.deepEqual(initial[0].position, initial[1].position);
    assert.equal(initial[0].position.sequence, 1);
    assert.equal(
      fleet.request({ kind: "set", carId: "car-1", interval: "silent" }),
      "accepted",
    );
    await fleet.step();
    const deadline = performance.now() + 20000;
    for (const expected of [
      ["stale", "fresh"],
      ["stale", "stale"],
    ]) {
      const target = initial.map((view, i) => ({
        ...view,
        freshness: expected[i],
      }));
      let current = await pair();
      while (
        current.some((view, i) => view.freshness !== expected[i]) &&
        performance.now() < deadline
      ) {
        await wait(200, undefined, { signal });
        current = await pair();
      }
      assert.deepEqual(current, target);
    }
    assert.equal(fleet.request({ kind: "restore" }), "accepted");
    await fleet.step();
    for (const view of await pair()) {
      assert.equal(view.position.sequence, 3);
      assert.deepEqual(view.sequences, [2]);
      assert.equal(view.freshness, "fresh");
      assert.ok(view.received > initial[0].received);
    }
    assert.equal(fleet.request({ kind: "delay", carId: "car-1" }), "accepted");
    for (let i = 0; i < 6; i++) {
      await fleet.step();
    }
    assert.ok(checkedRelease);
    for (const view of await pair()) {
      assert.equal(view.position.sequence, 9);
      assert.deepEqual(view.sequences, [8]);
    }
  },
);
