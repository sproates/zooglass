import { execFileSync } from "node:child_process";
import { mkdir, readFile } from "node:fs/promises";
import { resolve, join } from "node:path";
import { cpus, platform, release, arch } from "node:os";
import { readyArtifacts, classpath, hash, hostClass } from "./artifact.js";
import { withCampaignSignals } from "./signals.js";
import { processSlot } from "./process.js";
import { assess, type Observation } from "./assessment.js";
import { cleanSource } from "./environment.js";
import { limits, schedule, requireValue as check } from "./protocol.js";
import { validateReport } from "./report.js";
import { readJson, save } from "./evidence.js";
export async function run(
  output: string,
  preparedPath: string,
  hostNote: string,
) {
  check(platform() !== "win32", "Comparison requires POSIX signal cleanup");
  return withCampaignSignals((signal) =>
    campaign(output, preparedPath, hostNote, signal),
  );
}
async function campaign(
  output: string,
  preparedPath: string,
  hostNote: string,
  external: AbortSignal,
) {
  external.throwIfAborted();
  check(
    hostNote.trim() && hostNote.length <= 4096,
    "Record bounded power/contention notes",
  );
  check(cpus().length >= 4, "At least four logical CPUs required");
  const prepared = await readyArtifacts(preparedPath);
  const identity = JSON.stringify(prepared);
  const commit = execFileSync("git", ["rev-parse", "HEAD"], {
    encoding: "utf8",
  }).trim();
  cleanSource();
  check(
    commit === prepared.sourceCommit,
    "Harness checkout differs from prepared source commit",
  );
  const root = resolve(output);
  await mkdir(root); // Existing evidence is never resumed or overwritten.
  const start = performance.now();
  await save(join(root, "manifest.json"), {
    format: "projection-cost-campaign/v1",
    commit,
    prepared,
    limits,
    slots: schedule(),
    host: {
      platform: platform(),
      release: release(),
      arch: arch(),
      logicalCpus: cpus().length,
      note: hostNote,
    },
    componentOnly: true,
    createdAt: new Date().toISOString(),
  });
  const stop = new AbortController();
  const cutoff = setTimeout(
    () => stop.abort(new Error("Frozen work cutoff")),
    limits.workMs,
  );
  const signal = AbortSignal.any([external, stop.signal]);
  const observations: Observation[] = [];
  let failure: string | undefined;
  try {
    for (const slot of schedule()) {
      signal.throwIfAborted();
      check(
        JSON.stringify(await readyArtifacts(preparedPath)) === identity,
        "Prepared artifacts changed",
      );
      const remaining = limits.workMs - (performance.now() - start);
      check(remaining > 0, "Frozen work cutoff reached");
      const directory = join(root, slot.id);
      await mkdir(directory);
      const args = [
        "-Xms512m",
        "-Xmx512m",
        "-cp",
        classpath(prepared, slot.arm),
        hostClass,
        slot.shape,
        slot.arm,
        join(directory, "result.json"),
      ];
      await save(join(directory, "input.json"), { ...slot, args, prepared });
      await processSlot(
        args,
        directory,
        Math.min(limits.processMs, remaining),
        signal,
        prepared.java.path,
      );
      check(
        JSON.stringify(await readyArtifacts(preparedPath)) === identity,
        "Prepared artifacts changed during process",
      );
      const report = validateReport(
        await readJson(join(directory, "result.json"), limits.reportBytes),
        slot,
      );
      const seals: Record<string, string> = {};
      for (const name of [
        "input.json",
        "result.json",
        "started.json",
        "process.json",
        "stdout.log",
        "stderr.log",
      ])
        seals[name] = hash(await readFile(join(directory, name)));
      await save(join(directory, "seal.json"), seals);
      observations.push({ slot, report });
      if (assess(observations).status === "inconclusive") break;
    }
  } catch (error) {
    failure = error instanceof Error ? error.message : String(error);
  } finally {
    clearTimeout(cutoff);
  }
  const result = failure
    ? { status: "infrastructureFailure", reason: failure, qualifies: false }
    : assess(observations);
  await save(join(root, "assessment.json"), {
    ...result,
    completedSlots: observations.map((item) => item.slot.id),
    elapsedMs: performance.now() - start,
    componentOnly: true,
  });
  if (failure) throw new Error(failure);
  return result;
}
