import { spawn, execFileSync } from "node:child_process";
import { mkdir, readFile, writeFile, stat } from "node:fs/promises";
import { resolve, join } from "node:path";
import { cpus, platform, release, arch } from "node:os";
import { artifacts, hash } from "./artifact.js";
import { withCampaignSignals } from "./signals.js";
import {
  assess,
  limits,
  schedule,
  validateReport,
  type Observation,
} from "./protocol.js";

const save = (path: string, value: unknown) =>
  writeFile(path, JSON.stringify(value, null, 2) + "\n", { flag: "wx" });

export async function processSlot(
  args: string[],
  directory: string,
  timeoutMs: number,
  signal: AbortSignal,
  executable = "java",
) {
  const stdout: Buffer[] = [],
    stderr: Buffer[] = [];
  let bytes = 0,
    killed = false;
  const child = spawn(executable, args, { stdio: ["ignore", "pipe", "pipe"] });
  let force: NodeJS.Timeout | undefined;
  const terminate = () => {
    if (killed) return;
    killed = true;
    child.kill("SIGTERM");
    force = setTimeout(() => child.kill("SIGKILL"), 2000);
  };
  const timer = setTimeout(terminate, timeoutMs);
  signal.addEventListener("abort", terminate, { once: true });
  if (signal.aborted) terminate();
  const collect = (chunks: Buffer[]) => (chunk: Buffer) => {
    bytes += chunk.length;
    if (bytes > 4 * 1024 * 1024) terminate();
    else chunks.push(chunk);
  };
  child.stdout.on("data", collect(stdout));
  child.stderr.on("data", collect(stderr));
  let launchError: string | undefined;
  child.on("error", (error) => {
    launchError = error.message;
  });
  const exited = new Promise<{
    code: number | null;
    signal: NodeJS.Signals | null;
  }>((done) => {
    child.once("close", (code, closedSignal) =>
      done({ code, signal: closedSignal }),
    );
  });
  const onParentExit = () => {
    child.kill("SIGKILL");
  };
  process.once("exit", onParentExit);
  try {
    await save(join(directory, "started.json"), {
      pid: child.pid,
      startedAt: new Date().toISOString(),
    });
  } catch (error) {
    terminate();
    await exited;
    clearTimeout(timer);
    if (force) clearTimeout(force);
    signal.removeEventListener("abort", terminate);
    process.removeListener("exit", onParentExit);
    throw error;
  }
  const result = await exited;
  process.removeListener("exit", onParentExit);
  clearTimeout(timer);
  if (force) clearTimeout(force);
  signal.removeEventListener("abort", terminate);
  await writeFile(join(directory, "stdout.log"), Buffer.concat(stdout), {
    flag: "wx",
  });
  await writeFile(join(directory, "stderr.log"), Buffer.concat(stderr), {
    flag: "wx",
  });
  await save(join(directory, "process.json"), {
    pid: child.pid,
    ...result,
    killed,
    launchError,
    cleanup: "closeObserved",
  });
  if (launchError || killed || result.code !== 0)
    throw new Error(
      `Proof process failed: ${launchError ?? result.signal ?? result.code}`,
    );
}

export async function run(
  output: string,
  proofJar: string,
  runtimeJar: string,
  hostNote: string,
) {
  if (platform() === "win32")
    throw new Error("Output proof campaign requires POSIX signal cleanup");
  return withCampaignSignals((signal) =>
    runCampaign(output, proofJar, runtimeJar, hostNote, signal),
  );
}

async function runCampaign(
  output: string,
  proofJar: string,
  runtimeJar: string,
  hostNote: string,
  external: AbortSignal,
) {
  external.throwIfAborted();
  if (!hostNote.trim())
    throw new Error("Record host contention/power conditions before running");
  if (cpus().length < 4) throw new Error("At least four logical CPUs required");
  const proof = resolve(proofJar),
    runtime = resolve(runtimeJar),
    root = resolve(output);
  const identity = await artifacts(proof, runtime);
  const commit = execFileSync("git", ["rev-parse", "HEAD"], {
    encoding: "utf8",
  }).trim();
  if (
    execFileSync("git", ["status", "--porcelain"], { encoding: "utf8" }).trim()
  )
    throw new Error("Freeze and commit proof source before execution");
  external.throwIfAborted();
  await mkdir(root); // Existing output is never resumed or overwritten.
  const slots = schedule();
  await save(join(root, "manifest.json"), {
    format: "output-component-campaign/v1",
    commit,
    ...identity,
    limits,
    slots,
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
  const start = performance.now();
  const stop = new AbortController();
  const cutoff = setTimeout(() => stop.abort(), limits.workMs);
  const signal = AbortSignal.any([stop.signal, external]);
  const observations: Observation[] = [];
  let failure: string | undefined;
  try {
    for (const slot of slots) {
      const remaining = limits.workMs - (performance.now() - start);
      if (remaining <= 0 || signal.aborted)
        throw new Error("Frozen work cutoff reached");
      const actual = await artifacts(proof, runtime);
      if (JSON.stringify(actual) !== JSON.stringify(identity))
        throw new Error("Prepared artifacts changed");
      const directory = join(root, slot.id);
      await mkdir(directory);
      await save(join(directory, "input.json"), {
        ...slot,
        ...identity,
        heapMiB: 512,
      });
      const resultPath = join(directory, "result.json");
      await processSlot(
        [
          "-Xms512m",
          "-Xmx512m",
          "-jar",
          proof,
          slot.shape,
          slot.arm,
          resultPath,
        ],
        directory,
        Math.min(limits.processMs, remaining),
        signal,
      );
      if ((await stat(resultPath)).size > 4 * 1024 * 1024)
        throw new Error("Process report exceeds evidence bound");
      const report = validateReport(
        JSON.parse(await readFile(resultPath, "utf8")),
        slot,
      );
      const files = [
        "input.json",
        "result.json",
        "process.json",
        "started.json",
        "stdout.log",
        "stderr.log",
      ];
      const hashes: Record<string, string> = {};
      for (const name of files)
        hashes[name] = hash(await readFile(join(directory, name)));
      await save(join(directory, "seal.json"), hashes);
      observations.push({ slot, report });
      if (assess(observations).status === "inconclusive") break;
    }
  } catch (error) {
    failure = error instanceof Error ? error.message : String(error);
  } finally {
    clearTimeout(cutoff);
  }
  const assessment = failure
    ? { status: "infrastructureFailure", reason: failure, qualified: [] }
    : assess(observations);
  await save(join(root, "assessment.json"), {
    ...assessment,
    completedSlots: observations.map(({ slot }) => slot.id),
    elapsedMs: performance.now() - start,
    componentOnly: true,
  });
  if (failure) throw new Error(failure);
  return assessment;
}
