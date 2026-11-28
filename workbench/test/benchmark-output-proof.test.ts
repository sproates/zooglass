import assert from "node:assert/strict";
import test from "node:test";
import {
  assess,
  schedule,
  validateReport,
  type Slot,
  type ProcessReport,
} from "../src/benchmark/output-proof/protocol.js";

function report(slot: Slot, elapsedNanos = 2_160_000_000): ProcessReport {
  const each = elapsedNanos / 128;
  const workers = slot.arm === "inline" ? 0 : slot.arm === "one" ? 1 : 4;
  const workerThreadIds = Array.from(
    { length: workers },
    (_, index) => index + 2,
  );
  const eligibleThreadIds =
    workers === 4 ? workerThreadIds : [...workerThreadIds, 1];
  const threadCpuNanos = Object.fromEntries([
    ["1", each],
    ...workerThreadIds.map((id) => [
      String(id),
      workers === 4 ? each / 2 : each,
    ]),
  ]);
  const ratio = workers === 0 ? 1 : 2;
  const batches = Array.from({ length: 128 }, () => ({
    elapsedNanos: each,
    coordinatorCallNanos: each,
    allocatedBytes: 0,
    gcCollections: 0,
    eligibleCpuNanos: each * ratio,
    workerThreadIds,
    eligibleThreadIds,
    coordinatorThreadId: 1,
    threadCpuNanos,
    completedJobs: workers === 0 ? 0 : 512,
    peakPendingMessages: workers === 0 ? 0 : 4,
    peakActiveEncoders: workers,
    queueDelayNanos: 0,
    encodingNanos: 0,
    rawWireSha256: "b".repeat(64),
    receipts: 512,
    frames: 512,
    snapshots: slot.shape === "hot-history" ? 1 : 16,
    frameBytes: 1024,
    semanticSha256: "a".repeat(64),
    inlineFallbacks: 0,
    cleanup: "verified",
  }));
  return {
    format: "output-component-process/v2",
    shape: slot.shape,
    arm: slot.arm,
    status: "valid",
    reason: "complete",
    warmupBatches: 4,
    measuredBatches: 128,
    elapsedNanos,
    eligibleCpuNanos: elapsedNanos * ratio,
    cpuRatio: ratio,
    batches,
  };
}

test("output proof schedule is finite and rotates arms independently for each shape", () => {
  const slots = schedule();
  assert.equal(slots.length, 27);
  assert.equal(new Set(slots.map(({ id }) => id)).size, 27);
  assert.deepEqual(
    slots.slice(0, 9).map(({ arm }) => arm),
    ["inline", "one", "four", "one", "four", "inline", "four", "inline", "one"],
  );
});

test("incomplete, tampered and reordered evidence cannot qualify", () => {
  const slot = schedule()[0];
  const valid = report(slot);
  validateReport(valid, slot);
  assert.equal(assess([{ slot, report: valid }]).status, "incomplete");
  assert.throws(
    () =>
      validateReport({ ...valid, elapsedNanos: valid.elapsedNanos + 1 }, slot),
    /timing/,
  );
  assert.throws(
    () => validateReport({ ...valid, batches: valid.batches.slice(1) }, slot),
    /inventory/,
  );
  const corrupt = structuredClone(valid);
  corrupt.batches[2].cleanup = "unknown";
  assert.throws(() => validateReport(corrupt, slot), /Unclean/);
  assert.throws(
    () => assess([{ slot: schedule()[1], report: report(schedule()[1]) }]),
    /prefix/,
  );
});

test("component selection requires paired gain, control limits and actual CPU overlap", () => {
  const observations = schedule().map((slot) => ({
    slot,
    report: report(
      slot,
      slot.arm === "inline"
        ? 3_600_000_000
        : slot.arm === "one"
          ? 2_520_000_000
          : 2_160_000_000,
    ),
  }));
  assert.deepEqual(assess(observations).qualified, ["one", "four"]);
  const noCpu = structuredClone(observations);
  for (const observation of noCpu) {
    if (observation.slot.arm === "inline") continue;
    observation.report.eligibleCpuNanos = observation.report.elapsedNanos;
    observation.report.cpuRatio = 1;
    observation.report.batches.forEach((batch) => {
      batch.eligibleCpuNanos = batch.elapsedNanos;
      batch.threadCpuNanos = Object.fromEntries(
        Object.keys(batch.threadCpuNanos).map((id) => [id, 0]),
      );
      batch.threadCpuNanos[String(batch.eligibleThreadIds[0])] =
        batch.elapsedNanos;
    });
  }
  assert.deepEqual(assess(noCpu).qualified, []);
  const mismatch = structuredClone(observations);
  mismatch[1].report.batches.forEach(
    (batch) => (batch.semanticSha256 = "b".repeat(64)),
  );
  assert.throws(() => assess(mismatch), /different output/);
});

test("prepared artifact admission requires its intended entry point and matching runtime", async () => {
  const { zipSync } = await import("fflate");
  const { mkdtemp, writeFile, rm } = await import("node:fs/promises");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");
  const { artifacts, hash } =
    await import("../src/benchmark/output-proof/artifact.js");
  const directory = await mkdtemp(join(tmpdir(), "output-proof-artifact-"));
  const proof = join(directory, "proof.jar"),
    runtime = join(directory, "runtime.jar");
  const dependency = Buffer.from("prepared runtime test bytes");
  const headers =
    "Manifest-Version: 1.0\nMain-Class: org.springframework.boot.loader.launch.JarLauncher\nStart-Class: io.zooglass.delivery.OutputProofHost\nOutput-Proof-Protocol: v2\n\n";
  const write = (manifest = headers, embedded = dependency) =>
    writeFile(
      proof,
      zipSync({
        "META-INF/MANIFEST.MF": Buffer.from(manifest),
        "BOOT-INF/classes/io/zooglass/delivery/OutputProofHost.class":
          new Uint8Array([1]),
        "BOOT-INF/lib/zooglass-0.1.0-SNAPSHOT-runtime.jar": embedded,
      }),
    );
  try {
    await writeFile(runtime, dependency);
    await write();
    assert.equal(
      (await artifacts(proof, runtime)).runtimeSha256,
      hash(dependency),
    );
    await write(headers.replace("Output-Proof-Protocol: v2\n", ""));
    await assert.rejects(artifacts(proof, runtime), /Expected prepared/);
    await write(
      headers.replace("Output-Proof-Protocol: v2", "Output-Proof-Protocol: v1"),
    );
    await assert.rejects(artifacts(proof, runtime), /Expected prepared/);
    await write(headers.replace("OutputProofHost", "OtherHost"));
    await assert.rejects(artifacts(proof, runtime), /Expected prepared/);
    await write(headers, Buffer.from("stale runtime"));
    await assert.rejects(
      artifacts(proof, runtime),
      /matching production runtime/,
    );
    await write(headers.replace("\n\n", "\nStart-Class: wrong.Host\n\n"));
    await assert.rejects(artifacts(proof, runtime), /Ambiguous manifest/);
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});

test("inclusive component thresholds accept exact boundaries and reject values just outside", () => {
  const make = (extraBalanced = 0, extraScaling = 0, extraControl = 0) =>
    schedule().map((slot) => {
      let elapsed = 3_600_000_000;
      if (slot.arm !== "inline")
        elapsed =
          slot.shape === "balanced-history"
            ? slot.arm === "one"
              ? 2_880_000_000 + extraBalanced
              : 2_592_000_000 + extraScaling
            : 3_960_000_000 + extraControl;
      return { slot, report: report(slot, elapsed) };
    });
  assert.deepEqual(assess(make()).qualified, ["one", "four"]);
  assert(!assess(make(256)).qualified.includes("one"));
  assert(!assess(make(0, 256)).qualified.includes("four"));
  assert.deepEqual(assess(make(0, 0, 256)).qualified, []);
});

test("missing and contradictory worker, ownership and raw-output evidence is rejected", () => {
  const slot = schedule()[1];
  for (const mutate of [
    (batch: ProcessReport["batches"][number]) =>
      delete (batch as Partial<typeof batch>).workerThreadIds,
    (batch: ProcessReport["batches"][number]) => {
      batch.workerThreadIds = [2, 3];
    },
    (batch: ProcessReport["batches"][number]) => {
      batch.eligibleThreadIds = [1];
    },
    (batch: ProcessReport["batches"][number]) => {
      batch.threadCpuNanos = {};
    },
    (batch: ProcessReport["batches"][number]) => {
      batch.threadCpuNanos["2"]--;
    },
    (batch: ProcessReport["batches"][number]) => {
      batch.completedJobs = 511;
    },
    (batch: ProcessReport["batches"][number]) => {
      batch.peakPendingMessages = 9;
    },
    (batch: ProcessReport["batches"][number]) => {
      batch.peakActiveEncoders = 2;
    },
    (batch: ProcessReport["batches"][number]) => {
      batch.rawWireSha256 = "";
    },
  ]) {
    const corrupted = structuredClone(report(slot));
    mutate(corrupted.batches[0]);
    assert.throws(() => validateReport(corrupted, slot));
  }
});

test("revised proof rejects historical format and original batch inventory", () => {
  const slot = schedule()[0];
  const current = report(slot);
  validateReport(current, slot);
  assert.equal(current.batches.length, 128);
  assert.throws(
    () =>
      validateReport(
        { ...current, format: "output-component-process/v1" },
        slot,
      ),
    /identity/,
  );
  assert.throws(
    () =>
      validateReport(
        {
          ...current,
          measuredBatches: 36,
          batches: current.batches.slice(0, 36),
        },
        slot,
      ),
    /inventory/,
  );
});
