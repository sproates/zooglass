import assert from "node:assert/strict";
import test from "node:test";
import {
  Precomputed,
  cacheLimits,
} from "../src/benchmark/multicore/precomputed.js";
import { expectedValue } from "../src/benchmark/multicore/workload.js";
import { calibration } from "../src/benchmark/multicore/calibration.js";

test("authored prefixes equal the independent fixture and cannot be mutated", () => {
  const cache = new Precomputed("balanced-history");
  assert.deepEqual(
    cache.prefix("entity-0", 66).values,
    expectedValue("balanced-history", "entity-0", 66),
  );
  assert.deepEqual(cache.prefix("entity-0", 3).sequences, [1, 2, 3]);
  assert.equal(cache.value("entity-0", 2).marker, "entity-0:2");
  assert.equal(cache.usage.payloads, 1140);
  assert(cache.usage.references < cacheLimits.references);
  assert.equal(
    cache.usage.encodedBytes,
    0,
    "This cache retains objects and references, no encoded buffers",
  );
  assert.throws(() =>
    Object.assign(cache.value("entity-0", 2), { marker: "corrupt" }),
  );
  assert.throws(() => cache.prefix("entity-0", 67));
  assert.throws(() => cache.prefix("unknown", 1));
});

test("preparation fails closed at explicit representation bounds", () => {
  for (const key of ["payloads", "arrays", "references"] as const) {
    assert.throws(
      () => new Precomputed("balanced-history", { ...cacheLimits, [key]: 1 }),
      /limit exceeded/,
    );
  }
});

test(
  "calibration owns a separate child and cancellation joins it",
  { timeout: 15000 },
  async () => {
    const controller = new AbortController();
    const fixture = await calibration("balanced-history", controller.signal);
    assert.notEqual(fixture.processId, process.pid);
    controller.abort(new Error("test cancellation"));
    await fixture.close();
    assert.throws(() => process.kill(fixture.processId, 0), { code: "ESRCH" });
    await fixture.close();
  },
);

test("already cancelled calibration cannot launch a process", async () => {
  await assert.rejects(
    calibration(
      "balanced-history",
      AbortSignal.abort(new Error("cancel before launch")),
    ),
    /cancel before launch/,
  );
});

test(
  "unexpected calibration death cannot count as orderly cleanup",
  { timeout: 15000 },
  async () => {
    const fixture = await calibration("balanced-history");
    process.kill(fixture.processId, "SIGKILL");
    await assert.rejects(fixture.close(), /exited unexpectedly/);
    assert.throws(() => process.kill(fixture.processId, 0), { code: "ESRCH" });
  },
);
