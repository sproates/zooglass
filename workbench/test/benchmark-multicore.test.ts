import assert from "node:assert/strict";
import test from "node:test";
import {
  shapes,
  activeEntities,
  configuration,
  payload,
  protocol,
  verifySnapshot,
} from "../src/benchmark/multicore/workload.js";
import { calibration } from "../src/benchmark/multicore/calibration.js";
import { drive } from "../src/benchmark/multicore/driver.js";

import { plan } from "../src/benchmark/multicore/runner.js";

test("finite plan freezes one view, four connections and bounded history", () => {
  assert.equal(plan.length, 6);
  assert.deepEqual(
    plan.map((p) => p.profiled),
    [false, true, true, false, false, true],
  );
  for (const shape of shapes) {
    assert.equal(configuration(shape).views.length, 1);
    assert.equal(configuration(shape).storage, "memory");
    const maximum =
      protocol.seedPerActive +
      Math.ceil(
        (protocol.warmup + protocol.publications) / activeEntities(shape),
      );
    assert(maximum <= protocol.maxHistoryEntries);
    assert.equal(
      Buffer.byteLength(JSON.stringify(payload("entity-99", maximum))),
      protocol.payloadBytes,
    );
  }
});

function frame() {
  return {
    viewId: "state",
    entityId: "entity-0",
    version: 4,
    data: { value: [payload("entity-0", 1), payload("entity-0", 2)] },
    provenance: {
      value: {
        sourceId: "multicore",
        epoch: "run",
        sourceEntityId: "entity-0",
      },
    },
    publicationSequences: { value: [1, 2] },
    status: {
      publication: "ready",
      missingFields: [],
      missingRequiredFields: [],
      fields: {
        value: {
          freshness: "unspecified",
          receivedAtMillis: null,
          inputs: ["multicore"],
        },
      },
      inputs: {
        multicore: {
          state: "observed",
          mode: "untracked",
          epoch: "run",
          sourceEntityId: "entity-0",
          startSequence: null,
          observedThrough: null,
          watermarkThrough: null,
          completeThrough: null,
          completeness: "unknown",
          admissionFloor: 1,
          sourceContractViolated: false,
          missingRanges: [],
        },
      },
    },
  };
}
test("history oracle detects omitted, reordered and substituted values", () => {
  verifySnapshot("balanced-history", "entity-0", 2, frame());
  for (const mutate of [
    (f: ReturnType<typeof frame>) => f.data.value.pop(),
    (f: ReturnType<typeof frame>) => f.data.value.reverse(),
    (f: ReturnType<typeof frame>) => {
      f.data.value[1].marker = "wrong";
    },
    (f: ReturnType<typeof frame>) => {
      f.provenance.value.sourceId = "wrong";
    },
    (f: ReturnType<typeof frame>) => {
      f.publicationSequences.value = [2];
    },
    (f: ReturnType<typeof frame>) => {
      f.status.publication = "waiting";
    },
  ]) {
    const invalid = frame();
    mutate(invalid);
    assert.throws(() =>
      verifySnapshot("balanced-history", "entity-0", 2, invalid),
    );
  }
});
for (const shape of shapes) {
  test(
    `fixed-work driver verifies full ${shape} fixture and shuts down`,
    { timeout: 30000 },
    async () => {
      const fixture = await calibration(shape);
      try {
        const result = await drive(
          fixture.baseUrl,
          shape,
          AbortSignal.timeout(25000),
        );
        assert.equal(result.receiptCount, 512);
        assert.equal(result.frameCount, 512);
        assert.equal(result.finalSnapshots, activeEntities(shape));
        assert.equal(result.correctness, "passed");
      } finally {
        await fixture.close();
      }
    },
  );
}

test("snapshot oracle checks stream status and field freshness, not only values", () => {
  for (const mutate of [
    (f: ReturnType<typeof frame>) => {
      f.status.inputs.multicore.epoch = "wrong";
    },
    (f: ReturnType<typeof frame>) => {
      f.status.inputs.multicore.admissionFloor = 2;
    },
    (f: ReturnType<typeof frame>) => {
      f.status.fields.value.freshness = "stale";
    },
  ]) {
    const invalid = frame();
    mutate(invalid);
    assert.throws(() =>
      verifySnapshot("balanced-history", "entity-0", 2, invalid),
    );
  }
});
