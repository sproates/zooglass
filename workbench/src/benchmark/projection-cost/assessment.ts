import {
  requireValue as check,
  schedule,
  shapes,
  type Shape,
  type Slot,
} from "./protocol.js";
import { validateReport, type ProcessReport } from "./report.js";
export interface Observation {
  slot: Slot;
  report: ProcessReport;
}
export function assess(observations: Observation[]) {
  const slots = schedule();
  check(observations.length <= slots.length, "Extra process evidence");
  for (const [index, item] of observations.entries()) {
    const expected = slots[index];
    check(
      item.slot.id === expected.id &&
        item.slot.arm === expected.arm &&
        item.slot.shape === expected.shape &&
        item.slot.repetition === expected.repetition,
      "Schedule is not a frozen prefix",
    );
    validateReport(item.report, item.slot);
    const first = observations.find(
      (other) => other.slot.shape === item.slot.shape,
    )!.report;
    check(
      first.batches[0].semanticSha256 ===
        item.report.batches[0].semanticSha256 &&
        first.batches[0].frameBytes === item.report.batches[0].frameBytes,
      "Arms produced different output",
    );
    check(
      item.report.java === observations[0].report.java &&
        item.report.processors === observations[0].report.processors,
      "Process environments differ",
    );
  }
  if (observations.some((item) => item.report.status !== "valid"))
    return {
      status: "inconclusive",
      reason: "measuredDurationBelowOneSecond",
      qualifies: false,
    };
  if (observations.length < slots.length)
    return {
      status: "incomplete",
      reason: "scheduleIncomplete",
      qualifies: false,
    };
  const pairs = (shape: Shape) =>
    [1, 2, 3].map((repetition) => {
      const find = (arm: Slot["arm"]) =>
        observations.find(
          (item) =>
            item.slot.shape === shape &&
            item.slot.arm === arm &&
            item.slot.repetition === repetition,
        )!.report;
      const original = find("original"),
        projected = find("projected");
      return { repetition, original, projected };
    });
  const balanced = pairs("balanced-history");
  const qualifies =
    balanced.every(
      ({ original: o, projected: p }) =>
        p.elapsedNanos < o.elapsedNanos && p.allocatedBytes < o.allocatedBytes,
    ) &&
    balanced.filter(
      ({ original: o, projected: p }) =>
        20n * BigInt(p.elapsedNanos) <= 19n * BigInt(o.elapsedNanos),
    ).length >= 2 &&
    (["hot-history", "balanced-latest"] as const).every(
      (shape) =>
        pairs(shape).filter(
          ({ original: o, projected: p }) =>
            20n * BigInt(p.elapsedNanos) <= 21n * BigInt(o.elapsedNanos),
        ).length >= 2,
    );
  const details = shapes.map((shape) => ({
    shape,
    pairs: pairs(shape).map(({ repetition, original: o, projected: p }) => ({
      repetition,
      reduction: (o.elapsedNanos - p.elapsedNanos) / o.elapsedNanos,
      original: {
        elapsedNanos: o.elapsedNanos,
        cpuNanos: o.cpuNanos,
        allocatedBytes: o.allocatedBytes,
        bytesPerPublication: o.allocatedBytes / (o.measuredBatches * 512),
      },
      projected: {
        elapsedNanos: p.elapsedNanos,
        cpuNanos: p.cpuNanos,
        allocatedBytes: p.allocatedBytes,
        bytesPerPublication: p.allocatedBytes / (p.measuredBatches * 512),
      },
    })),
  }));
  return {
    status: "complete",
    reason: "componentEvidenceOnly",
    qualifies,
    details,
  };
}
