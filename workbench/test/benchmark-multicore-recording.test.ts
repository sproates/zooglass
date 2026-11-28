import assert from "node:assert/strict";
import test from "node:test";
import { analyse } from "../src/benchmark/multicore/recording.js";
import {
  assess,
  slots,
} from "../src/benchmark/multicore/correction-schedule.js";

const root = "io/zooglass/runtime/";
const signatures = {
  apply:
    "(Lio/zooglass/runtime/Publication;Lio/zooglass/runtime/PublicationExplanation;)Lio/zooglass/runtime/PublicationOutcome;",
  install:
    "(Lio/zooglass/runtime/StateImage;JLjava/util/Map;Lio/zooglass/runtime/ViewTransitions$Result;Lio/zooglass/runtime/ReceiptClock$Sample;)V",
  evaluate:
    "(Lio/zooglass/runtime/Publication;Ltools/jackson/databind/JsonNode;Lio/zooglass/runtime/StateImage$StoredView;ILjava/lang/Long;JLio/zooglass/runtime/PublicationExplanation$Target;)Lio/zooglass/runtime/BoundView$Evaluation;",
};
const startEpochMs = Date.parse("2026-11-28T00:00:00Z");
const window = {
  startEpochMs,
  endEpochMs: startEpochMs + 20,
  guardStartEpochMs: startEpochMs - 105,
  guardEndEpochMs: startEpochMs + 125,
};
function trace(
  name: keyof typeof signatures,
  ms: number,
  durationMs: number,
  thread: number,
) {
  return {
    type: "jdk.MethodTrace",
    values: {
      startTime: new Date(startEpochMs + ms).toISOString(),
      duration: `PT${durationMs / 1000}S`,
      eventThread: { javaThreadId: thread },
      method: {
        name,
        type: {
          name: root + (name === "evaluate" ? "BoundView" : "ViewCoordinator"),
        },
        descriptor: signatures[name],
      },
    },
  };
}
const calls = () => [
  trace("apply", 0, 10, 3),
  trace("evaluate", 1, 2, 3),
  trace("install", 4, 5, 3),
  trace("apply", 12, 6, 7),
  trace("evaluate", 12, 1, 7),
  trace("install", 15, 2, 7),
];
const read = (events: unknown[], elapsed = 20) =>
  analyse({ recording: { events } }, 2, elapsed, window);

test("each exclusive interval uses its own thread's containing apply; warm-up and wrapper are excluded", () => {
  const wrapper = trace("apply", 0, 10, 3);
  wrapper.values.method.descriptor =
    "(Lio/zooglass/runtime/Publication;)Lio/zooglass/runtime/PublicationOutcome;";
  const timing = read([
    ...calls().reverse(),
    trace("evaluate", -150, 1, 5),
    wrapper,
    {
      type: "jdk.ExecutionSample",
      values: { startTime: new Date(startEpochMs - 3).toISOString() },
    },
  ]);
  assert.equal(timing.callsPerMethod, 2);
  assert.equal(timing.applyMs, 16);
  assert.equal(timing.installMs, 7);
  assert.equal(timing.evaluationMs, 3);
  assert.equal(timing.applyExcludingInstallMs, 9);
  assert.equal(timing.idealFractionIfAllPreinstallTimeRemoved, 9 / 20);
  assert.equal(timing.evaluationOnlyFourWorkerReduction, (0.75 * 3) / 20);
  assert.equal(timing.excludedCalls.evaluate, 1);
  assert.equal(timing.excludedSamples, 1);
});
test("counts alone cannot admit duplicate, wrong-thread, overlapping or detached child intervals", () => {
  const replace = (index: number, replacement: ReturnType<typeof trace>) => {
    const events = calls();
    events[index] = replacement;
    return events;
  };
  assert.throws(() => read(calls().slice(1)), /Cohort mismatch/);
  assert.throws(() => read([...calls(), calls()[1]]), /Cohort mismatch/);
  assert.throws(() => read(replace(1, trace("evaluate", 1, 2, 7))), /thread/);
  assert.throws(
    () => read(replace(1, trace("evaluate", 3, 2, 3))),
    /overlapping/,
  );
  assert.throws(() => read(replace(2, trace("install", 4, 7, 3))), /Unmatched/);
  assert.throws(
    () => read(replace(3, trace("apply", 9, 9, 7))),
    /Overlapping serial/,
  );
  const wrong = calls();
  wrong[0].values.method.descriptor = "()V";
  assert.throws(() => read(wrong), /signature/);
});
test("ambiguous clock boundaries and drift fail while exact nanosecond ordering survives parsing", () => {
  assert.throws(
    () => read([...calls(), trace("install", -10, 1, 2)]),
    /ambiguous/,
  );
  assert.throws(
    () => read([...calls(), trace("install", -110, 110, 2)]),
    /Partial/,
  );
  assert.throws(() => read(calls(), 30), /drift/);
  const events = calls();
  events[1] = trace("evaluate", 1, 1, 3);
  events[1].values.startTime = "2026-11-28T00:00:00.001000001Z";
  events[1].values.duration = "PT0.003000000S"; // ends a nanosecond after install begins
  assert.throws(() => read(events), /overlapping/);
});

function observations() {
  return slots.map(({ kind }) => ({
    elapsedMs: kind === "service" ? 100 : 45,
    correctness: "passed",
    creditToNextSendP99Ms: 1,
    receiptCount: 512,
    frameCount: 512,
    finalSnapshots: 16,
    measuredBytes: 1000,
  }));
}
test("bracketed calibration and observer pairs enforce frozen thresholds on the first decidable prefix", () => {
  const ok = observations();
  ok[2].elapsedMs = 110;
  ok[3].elapsedMs = 95;
  ok[6].elapsedMs = 100;
  const complete = assess(ok);
  assert.deepEqual(complete.reasons, []);
  assert.deepEqual(
    complete.pairs.map((p) => [p.control, p.profiled]),
    [
      ["service-1", "service-2"],
      ["service-4", "service-3"],
      ["service-5", "service-6"],
    ],
  );
  assert.equal(complete.calibrations.length, 6);
  assert.equal(complete.medianObserverRatio, 1);
  const slow = observations();
  slow[0].elapsedMs = 51;
  assert.deepEqual(assess(slow.slice(0, 1)).reasons, []);
  assert.equal(assess(slow.slice(0, 2)).reasons.length, 1);
  slow[0].elapsedMs = 50;
  slow[3].elapsedMs = 111;
  assert.deepEqual(assess(slow.slice(0, 4)).reasons, []);
  assert.match(assess(slow.slice(0, 5)).reasons.join(), /pair 2/);
  const closing = observations();
  closing[7].elapsedMs = 52;
  assert.equal(assess(closing).reasons.length, 3);
});
test("a dispatch, incomplete cohort or wire-size failure stops its own slot", () => {
  const results = observations();
  results[0].creditToNextSendP99Ms = 1.01;
  assert.match(assess(results.slice(0, 1)).reasons.join(), /dispatch/);
  results[0].creditToNextSendP99Ms = 0.25;
  results[1].frameCount--;
  results[1].measuredBytes--;
  assert.equal(assess(results.slice(0, 2)).reasons.length, 2);
});
