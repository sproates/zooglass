import { protocol } from "./workload.js";

export const thresholds = {
  calibrationHeadroom: 2,
  maximumProfileChange: 0.1,
  dispatchP99Ms: 1,
  workMs: 19 * 60000,
  cleanupMs: 60000,
} as const;
export const plan = [false, true, true, false, false, true].map(
  (profiled, i) => ({
    shape: "balanced-history" as const,
    profiled,
    pair: Math.floor(i / 2) + 1,
  }),
);
export const slots = [
  { id: "calibration-opening", kind: "calibration", profiled: false, pair: 0 },
  ...plan.map((arm, i) => ({
    id: "service-" + (i + 1),
    kind: "service",
    ...arm,
  })),
  { id: "calibration-closing", kind: "calibration", profiled: false, pair: 0 },
] as const;
export type Slot = (typeof slots)[number];
interface Observation {
  elapsedMs: number;
  measuredBytes: number;
  creditToNextSendP99Ms: number;
  correctness: string;
  receiptCount: number;
  frameCount: number;
  finalSnapshots: number;
}

// Evaluate only the prefix that actually ran. A failed threshold ends execution
// immediately, even when its partner or closing calibration has yet to run.
export function assess(results: readonly Observation[]) {
  if (!results.length || results.length > slots.length)
    throw new Error("Invalid schedule prefix");
  const reasons: string[] = [];
  const calibrations: { id: string; control: string; headroom: number }[] = [];
  const pairs: {
    pair: number;
    control: string;
    profiled: string;
    ratio: number;
  }[] = [];
  for (const [index, result] of results.entries()) {
    const { id } = slots[index];
    if (
      result.correctness !== "passed" ||
      result.receiptCount !== protocol.publications ||
      result.frameCount !== protocol.publications ||
      result.finalSnapshots !== protocol.balancedEntities ||
      !Number.isFinite(result.elapsedMs) ||
      result.elapsedMs <= 0
    )
      reasons.push(id + ": incomplete observations");
    if (
      !Number.isFinite(result.creditToNextSendP99Ms) ||
      result.creditToNextSendP99Ms < 0 ||
      result.creditToNextSendP99Ms > thresholds.dispatchP99Ms
    )
      reasons.push(id + ": dispatch p99");
    if (
      !Number.isSafeInteger(result.measuredBytes) ||
      result.measuredBytes <= 0 ||
      result.measuredBytes !== results[0].measuredBytes
    )
      reasons.push(id + ": live-frame bytes differ");
  }
  for (const [index, control] of results.entries()) {
    const slot = slots[index];
    if (slot.kind !== "service" || slot.profiled) continue;
    for (const [i, observation] of results.entries()) {
      const other = slots[i];
      if (other.kind === "calibration") {
        const headroom = control.elapsedMs / observation.elapsedMs;
        calibrations.push({ id: other.id, control: slot.id, headroom });
        if (headroom < thresholds.calibrationHeadroom)
          reasons.push(other.id + " headroom vs " + slot.id);
      } else if (other.profiled && other.pair === slot.pair) {
        const ratio = observation.elapsedMs / control.elapsedMs;
        pairs.push({
          pair: slot.pair,
          control: slot.id,
          profiled: other.id,
          ratio,
        });
        if (
          ratio < 1 - thresholds.maximumProfileChange ||
          ratio > 1 + thresholds.maximumProfileChange
        ) {
          reasons.push("observer difference in pair " + slot.pair);
        }
      }
    }
  }
  const ratios = pairs.map((pair) => pair.ratio).sort((a, b) => a - b);
  const n = ratios.length;
  return {
    reasons,
    calibrations,
    pairs,
    medianObserverRatio: n ? (ratios[(n - 1) >> 1] + ratios[n >> 1]) / 2 : null,
  };
}
