export const shapes = [
  "balanced-history",
  "hot-history",
  "balanced-latest",
] as const;
export const arms = ["inline", "one", "four"] as const;
export type Shape = (typeof shapes)[number];
export type Arm = (typeof arms)[number];
export interface Slot {
  id: string;
  shape: Shape;
  arm: Arm;
  repetition: number;
}
export const limits = {
  processMs: 60_000,
  workMs: 27 * 60_000,
  invocationMs: 30 * 60_000,
  warmupBatches: 4,
  measuredBatches: 128,
  publications: 512,
  minimumMeasuredNanos: 1_000_000_000,
} as const;

export function schedule(): Slot[] {
  return shapes.flatMap((shape) =>
    [0, 1, 2].flatMap((repetition) =>
      [0, 1, 2].map((offset) => {
        const arm = arms[(repetition + offset) % arms.length];
        return {
          id: `${shape}-${repetition + 1}-${arm}`,
          shape,
          arm,
          repetition: repetition + 1,
        };
      }),
    ),
  );
}

export interface Batch {
  elapsedNanos: number;
  eligibleCpuNanos: number;
  receipts: number;
  frames: number;
  snapshots: number;
  frameBytes: number;
  semanticSha256: string;
  rawWireSha256: string;
  workerThreadIds: number[];
  eligibleThreadIds: number[];
  coordinatorThreadId: number;
  threadCpuNanos: Record<string, number>;
  completedJobs: number;
  peakPendingMessages: number;
  peakActiveEncoders: number;
  queueDelayNanos: number;
  encodingNanos: number;
  inlineFallbacks: number;
  cleanup: string;
  [key: string]: unknown;
}
export interface ProcessReport {
  format: string;
  shape: Shape;
  arm: Arm;
  status: "valid" | "inconclusive";
  reason: string;
  warmupBatches: number;
  measuredBatches: number;
  elapsedNanos: number;
  eligibleCpuNanos: number;
  cpuRatio: number;
  batches: Batch[];
}

function require(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}
const integer = (value: unknown) =>
  Number.isSafeInteger(value) && (value as number) >= 0;

export function validateReport(raw: unknown, slot: Slot): ProcessReport {
  require(raw && typeof raw === "object", "Missing process report");
  const report = raw as ProcessReport;
  require(report.format === "output-component-process/v2" &&
    report.shape === slot.shape &&
    report.arm === slot.arm, "Process identity mismatch");
  require(report.warmupBatches === limits.warmupBatches &&
    report.measuredBatches === limits.measuredBatches &&
    Array.isArray(report.batches) &&
    report.batches.length === limits.measuredBatches, "Wrong batch inventory");
  for (const batch of report.batches) {
    require(integer(batch.elapsedNanos) &&
      batch.elapsedNanos > 0 &&
      batch.elapsedNanos <= limits.processMs * 1_000_000 &&
      integer(batch.eligibleCpuNanos), "Invalid timing");
    const workers = slot.arm === "inline" ? 0 : slot.arm === "one" ? 1 : 4;
    const validIds = (ids: unknown): ids is number[] =>
      Array.isArray(ids) &&
      ids.every((id) => integer(id) && id > 0) &&
      new Set(ids).size === ids.length;
    require(validIds(batch.workerThreadIds) &&
      batch.workerThreadIds.length === workers &&
      validIds(batch.eligibleThreadIds) &&
      integer(batch.coordinatorThreadId) &&
      batch.coordinatorThreadId > 0 &&
      !batch.workerThreadIds.includes(
        batch.coordinatorThreadId,
      ), "Invalid CPU thread inventory");
    const eligible =
      slot.arm === "four"
        ? batch.workerThreadIds
        : [...batch.workerThreadIds, batch.coordinatorThreadId];
    require(batch.eligibleThreadIds.length === eligible.length &&
      eligible.every((id) =>
        batch.eligibleThreadIds.includes(id),
      ), "Eligible CPU thread mismatch");
    const allIds = [...batch.workerThreadIds, batch.coordinatorThreadId];
    require(batch.threadCpuNanos &&
      typeof batch.threadCpuNanos === "object" &&
      !Array.isArray(batch.threadCpuNanos) &&
      Object.keys(batch.threadCpuNanos).length === allIds.length &&
      allIds.every(
        (id) =>
          Object.hasOwn(batch.threadCpuNanos, String(id)) &&
          integer(batch.threadCpuNanos[String(id)]) &&
          batch.threadCpuNanos[String(id)] <= batch.elapsedNanos,
      ), "Missing or invalid per-thread CPU evidence");
    require(batch.eligibleCpuNanos ===
      eligible.reduce(
        (sum, id) => sum + batch.threadCpuNanos[String(id)],
        0,
      ), "Eligible CPU total does not match thread deltas");
    require(integer(batch.coordinatorCallNanos) &&
      (batch.coordinatorCallNanos as number) <= batch.elapsedNanos &&
      integer(batch.allocatedBytes) &&
      integer(batch.gcCollections), "Missing runtime observation evidence");
    require(batch.completedJobs === (workers === 0 ? 0 : limits.publications) &&
      integer(batch.peakPendingMessages) &&
      batch.peakPendingMessages <= 8 &&
      integer(batch.peakActiveEncoders) &&
      batch.peakActiveEncoders <= workers &&
      integer(batch.queueDelayNanos) &&
      integer(batch.encodingNanos) &&
      (workers > 0
        ? batch.peakPendingMessages >= 1 && batch.peakActiveEncoders >= 1
        : batch.peakPendingMessages === 0 &&
          batch.queueDelayNanos === 0 &&
          batch.encodingNanos ===
            0), "Missing or inconsistent pipeline ownership evidence");
    require(batch.receipts === limits.publications &&
      batch.frames === limits.publications &&
      batch.snapshots ===
        (slot.shape === "hot-history"
          ? 1
          : 16), "Incomplete correctness observations");
    require(integer(batch.frameBytes) &&
      batch.frameBytes > 0 &&
      /^[a-f0-9]{64}$/.test(batch.semanticSha256) &&
      /^[a-f0-9]{64}$/.test(batch.rawWireSha256), "Missing output evidence");
    require(batch.cleanup === "verified" &&
      batch.inlineFallbacks === 0, "Unclean process or unexpected fallback");
    require(batch.semanticSha256 === report.batches[0].semanticSha256 &&
      batch.frameBytes ===
        report.batches[0].frameBytes, "Fresh batches diverged");
  }
  const elapsed = report.batches.reduce(
    (sum, batch) => sum + batch.elapsedNanos,
    0,
  );
  const cpu = report.batches.reduce(
    (sum, batch) => sum + batch.eligibleCpuNanos,
    0,
  );
  require(integer(elapsed) &&
    elapsed <= limits.processMs * 1_000_000 &&
    integer(cpu), "Process timing outside finite budget");
  require(report.elapsedNanos === elapsed &&
    report.eligibleCpuNanos === cpu &&
    report.cpuRatio === cpu / elapsed, "Process timing does not match batches");
  const valid = elapsed >= limits.minimumMeasuredNanos;
  require(report.status === (valid ? "valid" : "inconclusive") &&
    report.reason ===
      (valid
        ? "complete"
        : "measuredDurationBelowOneSecond"), "Invalid process outcome");
  return report;
}

export interface Observation {
  slot: Slot;
  report: ProcessReport;
}

export function assess(observations: Observation[]) {
  const expected = schedule();
  for (const [index, observation] of observations.entries()) {
    require(JSON.stringify(observation.slot) ===
      JSON.stringify(expected[index]), "Schedule is not a frozen prefix");
    validateReport(observation.report, observation.slot);
    const peer = observations.find(
      (value) => value.slot.shape === observation.slot.shape,
    );
    require(!peer ||
      (peer.report.batches[0].semanticSha256 ===
        observation.report.batches[0].semanticSha256 &&
        peer.report.batches[0].frameBytes ===
          observation.report.batches[0]
            .frameBytes), "Arms produced different output");
  }
  if (observations.some(({ report }) => report.status !== "valid"))
    return {
      status: "inconclusive",
      reason: "measuredDurationBelowOneSecond",
      qualified: [],
    };
  if (observations.length < expected.length)
    return {
      status: "incomplete",
      reason: "scheduleIncomplete",
      qualified: [],
    };
  const find = (shape: Shape, arm: Arm, repetition: number) =>
    observations.find(
      (item) =>
        item.slot.shape === shape &&
        item.slot.arm === arm &&
        item.slot.repetition === repetition,
    )!.report;
  const reduction = (shape: Shape, candidate: Arm, reference: Arm) =>
    [1, 2, 3].map(
      (repetition) =>
        1 -
        find(shape, candidate, repetition).elapsedNanos /
          find(shape, reference, repetition).elapsedNanos,
    );
  const details = (["one", "four"] as const).map((arm) => {
    const balanced = reduction("balanced-history", arm, "inline");
    const controls = ["hot-history", "balanced-latest"].map((shape) => ({
      shape,
      reductions: reduction(shape as Shape, arm, "inline"),
    }));
    const cpuRatios = [1, 2, 3].map(
      (n) => find("balanced-history", arm, n).cpuRatio,
    );
    const workerScaling = reduction("balanced-history", "four", "one");
    const pair = (shape: Shape, candidate: Arm, reference: Arm) =>
      [1, 2, 3].map((repetition) => ({
        candidate: BigInt(find(shape, candidate, repetition).elapsedNanos),
        reference: BigInt(find(shape, reference, repetition).elapsedNanos),
      }));
    const balancedPairs = pair("balanced-history", arm, "inline");
    const scalingPairs = pair("balanced-history", "four", "one");
    const qualifies =
      balancedPairs.every(
        ({ candidate, reference }) => candidate < reference,
      ) &&
      balancedPairs.filter(
        ({ candidate, reference }) => 5n * candidate <= 4n * reference,
      ).length >= 2 &&
      (["hot-history", "balanced-latest"] as const).every(
        (shape) =>
          pair(shape, arm, "inline").filter(
            ({ candidate, reference }) => 10n * candidate <= 11n * reference,
          ).length >= 2,
      ) &&
      [1, 2, 3].every((n) => {
        const report = find("balanced-history", arm, n);
        return (
          10n * BigInt(report.eligibleCpuNanos) >
          11n * BigInt(report.elapsedNanos)
        );
      }) &&
      (arm === "one" ||
        (scalingPairs.every(
          ({ candidate, reference }) => candidate < reference,
        ) &&
          scalingPairs.filter(
            ({ candidate, reference }) => 10n * candidate <= 9n * reference,
          ).length >= 2));
    return { arm, qualifies, balanced, controls, cpuRatios, workerScaling };
  });
  return {
    status: "complete",
    reason: "componentEvidenceOnly",
    qualified: details
      .filter((value) => value.qualifies)
      .map((value) => value.arm),
    details,
  };
}
