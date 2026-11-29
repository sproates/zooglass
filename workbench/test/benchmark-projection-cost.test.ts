import assert from "node:assert/strict";
import test from "node:test";
import {
  assess,
  type Observation,
} from "../src/benchmark/projection-cost/assessment.js";
import {
  batchCount,
  limits,
  schedule,
  sum,
  type Slot,
} from "../src/benchmark/projection-cost/protocol.js";
import {
  validateReport,
  type Batch,
  type ProcessReport,
} from "../src/benchmark/projection-cost/report.js";

function report(
  slot: Slot,
  elapsed = 20_000_000,
  allocation = 1000,
): ProcessReport {
  const batches: Batch[] = Array.from(
    { length: batchCount(slot.shape) },
    (_, index) => ({
      batchIndex: index,
      elapsedNanos: elapsed,
      wallStartNanos: index * elapsed,
      counterStartsReadNanos: index * elapsed + 1,
      drainCompletedNanos: (index + 1) * elapsed - 2,
      counterEndsReadNanos: (index + 1) * elapsed - 1,
      wallEndNanos: (index + 1) * elapsed,
      submitterThreadId: 1,
      writerThreadId: index + 2,
      threadCpuNanos: { "1": 100, [index + 2]: 100 },
      threadAllocatedBytes: { "1": allocation - 1, [index + 2]: 1 },
      cpuNanos: 200,
      allocatedBytes: allocation,
      gcCollections: 0,
      receipts: 512,
      frames: 512,
      snapshots: slot.shape === "hot-history" ? 1 : 16,
      frameBytes: 8192,
      semanticSha256: "a".repeat(64),
      rawWireSha256: "b".repeat(64),
      acceptedTurns: 512,
      completedTurns: 512,
      completedCallbacks: 512,
      fullDrain: true,
      cleanup: "verified",
    }),
  );
  const elapsedNanos = elapsed * batches.length;
  return {
    format: "projection-cost-process/v1",
    shape: slot.shape,
    arm: slot.arm,
    warmupBatches: 4,
    measuredBatches: batches.length,
    status:
      elapsedNanos >= limits.minimumMeasuredNanos ? "valid" : "inconclusive",
    reason:
      elapsedNanos >= limits.minimumMeasuredNanos
        ? "complete"
        : "measuredDurationBelowOneSecond",
    elapsedNanos,
    cpuNanos: 200 * batches.length,
    allocatedBytes: allocation * batches.length,
    gcCollections: 0,
    processGcCollections: 0,
    java: "25-test",
    processors: 4,
    batches,
  };
}
function observations(
  candidate = 19_000_000,
  control = 21_000_000,
): Observation[] {
  return schedule().map((slot) => ({
    slot,
    report: report(
      slot,
      slot.arm === "original"
        ? 20_000_000
        : slot.shape === "balanced-history"
          ? candidate
          : control,
      slot.arm === "original" ? 1000 : 900,
    ),
  }));
}
test("projection comparison has exactly the frozen 18 slots and 3072 measured batches", () => {
  const slots = schedule();
  assert.equal(slots.length, 18);
  assert.equal(new Set(slots.map((slot) => slot.id)).size, 18);
  assert.equal(
    slots.reduce((count, slot) => count + batchCount(slot.shape), 0),
    3072,
  );
  assert.deepEqual(
    slots.map((slot) => slot.arm),
    [
      "original",
      "projected",
      "projected",
      "original",
      "original",
      "projected",
      "projected",
      "original",
      "original",
      "projected",
      "projected",
      "original",
      "original",
      "projected",
      "projected",
      "original",
      "original",
      "projected",
    ],
  );
});
test("inclusive five-percent thresholds use exact arithmetic", () => {
  assert.equal(assess(observations()).qualifies, true);
  assert.equal(assess(observations(19_000_001)).qualifies, false);
  assert.equal(assess(observations(19_000_000, 21_000_001)).qualifies, false);
  const unchangedAllocation = observations();
  for (const item of unchangedAllocation.filter(
    (item) =>
      item.slot.arm === "projected" && item.slot.shape === "balanced-history",
  ))
    item.report = report(item.slot, 19_000_000, 1000);
  assert.equal(assess(unchangedAllocation).qualifies, false);
});
test("short duration is inconclusive and a changed schedule or semantic digest is rejected", () => {
  const slot = schedule()[0];
  assert.equal(
    assess([{ slot, report: report(slot, 1_000_000) }]).status,
    "inconclusive",
  );
  const changed = observations();
  changed[1].report.batches.forEach(
    (batch) => (batch.semanticSha256 = "c".repeat(64)),
  );
  assert.throws(() => assess(changed), /different output/);
  assert.throws(() => assess(observations().reverse()), /frozen prefix/);
  assert.throws(
    () => assess([...observations(), observations()[0]]),
    /Extra process/,
  );
});
test("report rejects forged counters, missing boundaries and unfinished writer completion", () => {
  const slot = schedule()[0];
  const mutations: ((value: ProcessReport) => void)[] = [
    (value) => value.batches.pop(),
    (value) => value.allocatedBytes++,
    (value) => value.cpuNanos++,
    (value) => (value.batches[0].threadAllocatedBytes["3"] = 1),
    (value) => (value.batches[0].threadCpuNanos["1"] = -1),
    (value) => (value.batches[0].writerThreadId = 1),
    (value) => (value.batches[0].counterEndsReadNanos = -1),
    (value) =>
      (value.batches[0].counterStartsReadNanos =
        value.batches[0].wallEndNanos + 1),
    (value) => value.batches[0].completedTurns--,
    (value) => value.batches[0].completedCallbacks--,
    (value) => (value.batches[0].fullDrain = false),
    (value) => (value.batches[0].rawWireSha256 = ""),
    (value) => (value.batches[0].cleanup = "unknown"),
    (value) => value.batches[0].frames--,
  ];
  for (const mutate of mutations) {
    const value = report(slot);
    mutate(value);
    assert.throws(() => validateReport(value, slot));
  }
  assert.throws(() => sum([Number.MAX_SAFE_INTEGER, 1]), /overflow/);
});
