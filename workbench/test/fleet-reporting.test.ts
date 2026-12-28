import assert from "node:assert/strict";
import test from "node:test";
import { loadCars } from "../src/demos/vehicle/continuous/journeys.js";
import { fleetReporting } from "../src/demos/vehicle/operator/reporting.js";
import type { SourcePublication } from "../src/execution/publication-receipt.js";

const cars = await loadCars();
const carId = "car-1";
const slow = { kind: "set", carId, interval: 6 } as const;
const hold = { kind: "delay", carId } as const;
const restore = { kind: "restore" } as const;

function record() {
  const sent: SourcePublication[] = [];
  const fleet = fleetReporting(cars, async (event) => {
    sent.push(event);
  });
  function history(id = carId) {
    return sent
      .filter((event) => event.entityId === id)
      .map((event) => [
        (event.payload as { sequence: number }).sequence,
        event.publicationSequence,
      ]);
  }
  return { ...fleet, sent, history };
}

test("a changed interval starts immediately, a no-op keeps cadence and restore resumes all journeys", async () => {
  const fleet = record();
  assert.equal(fleet.request(slow), "unavailable");
  await fleet.step();
  assert.equal(fleet.request({ ...slow, carId: "unknown" }), "unknown-car");
  assert.equal(fleet.request(slow), "accepted");
  assert.equal(fleet.request(restore), "busy");
  assert.equal(fleet.state().effectiveTick, 1);
  assert.equal(fleet.state().feeds[0].interval, 1);
  await fleet.step();
  assert.equal(fleet.state().feeds[0].interval, 6);
  assert.equal(fleet.request(hold), "requires-every-tick");
  assert.equal(fleet.request(slow), "accepted");
  await fleet.step();
  assert.equal(
    fleet.request({ kind: "set", carId: "car-2", interval: "silent" }),
    "accepted",
  );
  for (let i = 0; i < 5; i++) {
    await fleet.step();
  }
  assert.deepEqual(fleet.history(), [
    [1, 1],
    [2, 2],
    [8, 3],
  ]);
  assert.deepEqual(fleet.history("car-2"), [
    [1, 1],
    [2, 2],
    [3, 3],
  ]);
  assert.equal(fleet.request(restore), "accepted");
  await fleet.step();
  assert.deepEqual(fleet.history().at(-1), [9, 4]);
  assert.deepEqual(fleet.history("car-2").at(-1), [9, 4]);
  assert.equal(fleet.history("car-6").length, 9);
  const normal = record();
  for (let i = 0; i < 9; i++) {
    await normal.step();
  }
  for (const id of [carId, "car-2"]) {
    const latest = (events: SourcePublication[]) =>
      events.findLast((e) => e.entityId === id)!.payload as {
        latitude: number;
        longitude: number;
      };
    const resumed = latest(fleet.sent);
    assert.equal(resumed.latitude, latest(normal.sent).latitude);
    assert.equal(resumed.longitude, latest(normal.sent).longitude);
  }
});

test("concurrent holds keep the sampled identity and release before the ordinary report", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 1000 });
  const fleet = record();
  await fleet.step();
  assert.equal(fleet.request(hold), "accepted");
  await fleet.step();
  assert.equal(fleet.state().feeds[0].heldReport, 2);
  for (const command of [hold, slow, restore]) {
    assert.equal(fleet.request(command), "holding");
  }
  assert.equal(fleet.request({ ...hold, carId: "car-2" }), "accepted");
  t.mock.timers.tick(5000);
  for (let i = 0; i < 5; i++) {
    await fleet.step();
  }
  assert.deepEqual(fleet.history(), [
    [1, 1],
    [3, 3],
    [4, 4],
    [5, 5],
    [6, 6],
    [2, 2],
    [7, 7],
  ]);
  const held = fleet.sent.find(
    (e) => e.entityId === carId && e.publicationSequence === 2,
  )!;
  assert.equal((held.payload as { observedAt: number }).observedAt, 1000);
  assert.deepEqual(fleet.state().feeds[0].released, { report: 2, after: 6 });
  assert.equal(fleet.state().feeds[1].heldReport, 3);
  assert.equal(fleet.request(restore), "holding");
  await fleet.step();
  assert.deepEqual(fleet.history("car-2").slice(-2), [
    [3, 3],
    [8, 8],
  ]);
  assert.equal(fleet.request(restore), "accepted");
});

test("a request during delivery waits until the next whole tick", async () => {
  let acknowledge!: () => void;
  const receipt = new Promise<void>((resolve) => {
    acknowledge = resolve;
  });
  const fleet = fleetReporting(cars, async (event) => {
    if (event.entityId === carId && event.publicationSequence === 2) {
      await receipt;
    }
  });
  await fleet.step();
  const delivery = fleet.step();
  await assert.rejects(fleet.step(), /already running/);
  assert.equal(fleet.request({ ...hold, carId: "car-6" }), "accepted");
  assert.equal(fleet.state().effectiveTick, 2);
  acknowledge();
  await delivery;
  assert.equal(fleet.state().feeds[5].heldReport, undefined);
  await fleet.step();
  assert.equal(fleet.state().feeds[5].heldReport, 3);
});

test("a failed held receipt never announces release or allows another tick", async () => {
  let held = false;
  const fleet = fleetReporting(cars, async (event) => {
    if (event.entityId === carId && event.publicationSequence === 2) {
      held = true;
      throw new Error("rejected");
    }
  });
  await fleet.step();
  fleet.request(hold);
  for (let i = 0; i < 5; i++) {
    await fleet.step();
  }
  assert.equal(held, false);
  await assert.rejects(fleet.step(), /rejected/);
  assert.equal(fleet.state().feeds[0].released, undefined);
  assert.equal(fleet.state().ready, false);
  assert.equal(fleet.request(restore), "unavailable");
  await assert.rejects(fleet.step(), /producer failed/);
});
