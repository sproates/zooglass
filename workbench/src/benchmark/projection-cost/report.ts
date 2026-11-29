import {
  batchCount,
  integer,
  limits,
  requireValue as check,
  sum,
  type Slot,
} from "./protocol.js";

export interface Batch {
  batchIndex: number;
  elapsedNanos: number;
  wallStartNanos: number;
  counterStartsReadNanos: number;
  drainCompletedNanos: number;
  counterEndsReadNanos: number;
  wallEndNanos: number;
  submitterThreadId: number;
  writerThreadId: number;
  threadCpuNanos: Record<string, number>;
  threadAllocatedBytes: Record<string, number>;
  cpuNanos: number;
  allocatedBytes: number;
  gcCollections: number;
  receipts: number;
  frames: number;
  snapshots: number;
  frameBytes: number;
  semanticSha256: string;
  rawWireSha256: string;
  acceptedTurns: number;
  completedTurns: number;
  completedCallbacks: number;
  fullDrain: boolean;
  cleanup: string;
}
export interface ProcessReport {
  format: string;
  shape: Slot["shape"];
  arm: Slot["arm"];
  warmupBatches: number;
  measuredBatches: number;
  status: "valid" | "inconclusive";
  reason: string;
  elapsedNanos: number;
  cpuNanos: number;
  allocatedBytes: number;
  gcCollections: number;
  processGcCollections: number;
  java: string;
  processors: number;
  batches: Batch[];
}
function counters(raw: unknown, ids: number[], maximum?: number): number {
  check(
    raw && typeof raw === "object" && !Array.isArray(raw),
    "Missing per-thread counters",
  );
  const values = raw as Record<string, unknown>;
  check(
    Object.keys(values).length === ids.length &&
      ids.every(
        (id) =>
          Object.hasOwn(values, String(id)) &&
          integer(values[id]) &&
          (maximum === undefined || (values[id] as number) <= maximum),
      ),
    "Invalid per-thread counters",
  );
  return sum(ids.map((id) => values[id] as number));
}
export function validateReport(raw: unknown, slot: Slot): ProcessReport {
  check(raw && typeof raw === "object", "Missing process report");
  const report = raw as ProcessReport;
  check(
    report.format === "projection-cost-process/v1" &&
      report.shape === slot.shape &&
      report.arm === slot.arm,
    "Process identity mismatch",
  );
  check(
    report.warmupBatches === limits.warmupBatches &&
      report.measuredBatches === batchCount(slot.shape) &&
      Array.isArray(report.batches) &&
      report.batches.length === batchCount(slot.shape),
    "Wrong batch inventory",
  );
  check(
    typeof report.java === "string" &&
      report.java.length > 0 &&
      report.java.length <= 256 &&
      integer(report.processors) &&
      report.processors >= 4,
    "Missing environment evidence",
  );
  const writers = new Set<number>();
  for (const [index, batch] of report.batches.entries()) {
    check(
      batch && typeof batch === "object" && batch.batchIndex === index,
      "Wrong batch order",
    );
    const times = [
      batch.wallStartNanos,
      batch.counterStartsReadNanos,
      batch.drainCompletedNanos,
      batch.counterEndsReadNanos,
      batch.wallEndNanos,
    ];
    check(
      times.every(integer) &&
        times.every((time, i) => i === 0 || time >= times[i - 1]) &&
        integer(batch.elapsedNanos) &&
        batch.elapsedNanos > 0 &&
        batch.elapsedNanos === batch.wallEndNanos - batch.wallStartNanos &&
        batch.wallEndNanos <= limits.processMs * 1_000_000 &&
        (index === 0 ||
          batch.wallStartNanos >= report.batches[index - 1].wallEndNanos),
      "Invalid measurement boundaries",
    );
    const ids = [batch.submitterThreadId, batch.writerThreadId];
    check(
      ids.every((id) => integer(id) && id > 0) && ids[0] !== ids[1],
      "Invalid counted thread identities",
    );
    check(
      batch.submitterThreadId === report.batches[0].submitterThreadId &&
        !writers.has(batch.writerThreadId),
      "Batch runtime thread identities were reused or changed",
    );
    writers.add(batch.writerThreadId);
    check(
      batch.cpuNanos ===
        counters(batch.threadCpuNanos, ids, batch.elapsedNanos),
      "CPU total does not match thread deltas",
    );
    check(
      batch.allocatedBytes === counters(batch.threadAllocatedBytes, ids),
      "Allocation total does not match thread deltas",
    );
    check(integer(batch.gcCollections), "Invalid GC evidence");
    check(
      batch.receipts === 512 &&
        batch.frames === 512 &&
        batch.snapshots === (slot.shape === "hot-history" ? 1 : 16),
      "Incomplete correctness observations",
    );
    check(
      integer(batch.acceptedTurns) &&
        batch.acceptedTurns >= 512 &&
        batch.completedTurns === batch.acceptedTurns &&
        batch.completedCallbacks === 512 &&
        batch.fullDrain === true &&
        batch.cleanup === "verified",
      "Incomplete writer drain or cleanup",
    );
    check(
      integer(batch.frameBytes) &&
        batch.frameBytes > 0 &&
        batch.frameBytes <= limits.retentionBytes &&
        typeof batch.semanticSha256 === "string" &&
        /^[a-f0-9]{64}$/.test(batch.semanticSha256) &&
        typeof batch.rawWireSha256 === "string" &&
        /^[a-f0-9]{64}$/.test(batch.rawWireSha256),
      "Missing output evidence",
    );
    check(
      batch.semanticSha256 === report.batches[0].semanticSha256 &&
        batch.frameBytes === report.batches[0].frameBytes,
      "Fresh batches diverged",
    );
  }
  for (const key of [
    "elapsedNanos",
    "cpuNanos",
    "allocatedBytes",
    "gcCollections",
  ] as const)
    check(
      report[key] === sum(report.batches.map((batch) => batch[key])),
      `Process ${key} does not match batches`,
    );
  check(
    report.elapsedNanos <= limits.processMs * 1_000_000 &&
      integer(report.processGcCollections) &&
      report.processGcCollections >= report.gcCollections,
    "Invalid process totals",
  );
  const valid = report.elapsedNanos >= limits.minimumMeasuredNanos;
  check(
    report.status === (valid ? "valid" : "inconclusive") &&
      report.reason === (valid ? "complete" : "measuredDurationBelowOneSecond"),
    "Invalid process outcome",
  );
  return report;
}
