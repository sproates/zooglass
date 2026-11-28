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
import { analyse, durationMs } from "../src/benchmark/multicore/recording.js";
import { plan } from "../src/benchmark/multicore/runner.js";

test("finite plan freezes one view, four connections and bounded history", () => {
  assert.equal(plan.length, 6);
  assert.deepEqual(
    plan.map((p) => p.profiled),
    [false, true, false, true, false, true],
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
const method = {
  type: { name: "io/zooglass/runtime/BoundView" },
  name: "evaluate",
  descriptor:
    "(Lio/zooglass/runtime/Publication;Ltools/jackson/databind/JsonNode;Lio/zooglass/runtime/StateImage$StoredView;ILjava/lang/Long;JLio/zooglass/runtime/PublicationExplanation$Target;)Lio/zooglass/runtime/BoundView$Evaluation;",
};
const trace = () => ({
  type: "jdk.MethodTrace",
  values: { method, startTime: "2026-11-28T18:00:00Z", duration: "PT0.002S" },
});
test("method evidence must match the cohort and never double count a wrapper", () => {
  const result = analyse({ recording: { events: [trace(), trace()] } }, 2, 10);
  assert.equal(result.evaluationMs, 4);
  assert.equal(result.optimisticFourWorkerReduction, 0.3);
  assert.throws(() => analyse({ recording: { events: [trace()] } }, 2, 10));
  assert.throws(() =>
    analyse({ recording: { events: [trace(), trace(), trace()] } }, 2, 10),
  );
  const wrong = trace();
  wrong.values.method = { ...method, descriptor: "()V" };
  assert.throws(() => analyse({ recording: { events: [wrong] } }, 1, 10));
  assert.throws(() => analyse({ recording: { events: [trace()] } }, 1, 1));
  assert(Math.abs(durationMs("PT0.000000001S") - 0.000001) < 1e-18);
  assert.throws(() => durationMs("missing"));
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

test("recording attribution excludes startup samples and rejects clock drift", () => {
  const start = Date.parse("2026-11-28T18:00:00Z");
  const window = { startEpochMs: start, endEpochMs: start + 10 };
  const sample = (at: string) => ({
    type: "jdk.ExecutionSample",
    values: { startTime: at },
  });
  const recording = {
    recording: {
      events: [
        trace(),
        sample("2026-11-28T17:59:59Z"),
        sample("2026-11-28T18:00:00.005Z"),
      ],
    },
  };
  const result = analyse(recording, 1, 10, window);
  assert.equal(result.excludedSamples, 1);
  assert.equal(result.samples.unknown, 1);
  assert.throws(
    () =>
      analyse(recording, 1, 10, {
        startEpochMs: start + 100,
        endEpochMs: start + 110,
      }),
    /outside/,
  );
  assert.throws(() => analyse(recording, 1, 100, window), /drift/);
});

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
