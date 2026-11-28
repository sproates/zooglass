import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { mkdir, writeFile, stat, readdir } from "node:fs/promises";
import { join, resolve } from "node:path";
import {
  executionIdentity,
  fileHash,
  hostConditions,
  serviceDirectory,
} from "../campaign/identity.js";
import { writeRecord } from "../campaign/journal-files.js";
import { startZooGlassSession } from "../../service/zooglass-session.js";
import { calibration } from "./calibration.js";
import { drive } from "./driver.js";
import { analyse, settings } from "./recording.js";
import { slots, thresholds, assess, type Slot } from "./correction-schedule.js";
import { cacheLimits } from "./precomputed.js";
import { configuration, protocol } from "./workload.js";
export { plan } from "./correction-schedule.js";

const exec = promisify(execFile);
const shape = "balanced-history";
const tool = (name: string) =>
  process.env.JAVA_HOME ? join(process.env.JAVA_HOME, "bin", name) : name;
const json = (path: string, value: unknown) =>
  writeFile(path, JSON.stringify(value, null, 2) + "\n", { flag: "wx" });
type Result = Awaited<ReturnType<typeof drive>>;

async function seal(directory: string, files: string[], signal: AbortSignal) {
  const hashes: Record<string, string> = {};
  for (const file of files) {
    signal.throwIfAborted();
    hashes[file] = await fileHash(join(directory, file), async () =>
      signal.throwIfAborted(),
    );
  }
  await writeRecord(join(directory, "seal.json"), hashes);
}

async function recordingTools(
  pid: number,
  config: string,
  recording: string,
  signal: AbortSignal,
) {
  await writeFile(config, settings, { flag: "wx" });
  async function command(args: string[], expected: string) {
    const { stdout } = await exec(tool("jcmd"), [String(pid), ...args], {
      signal,
      timeout: 15000,
      maxBuffer: 1024 * 1024,
      killSignal: "SIGKILL",
    });
    if (!stdout.includes(expected))
      throw new Error("Recording command failed: " + stdout);
  }
  return {
    beforeSeed: () =>
      command(
        ["JFR.start", "name=multicore", "settings=" + config, "maxsize=64m"],
        "Started recording",
      ),
    end: () =>
      command(
        ["JFR.stop", "name=multicore", "filename=" + recording],
        "Stopped recording",
      ),
  };
}

async function readTiming(
  directory: string,
  result: Result,
  signal: AbortSignal,
) {
  const recording = join(directory, "methods.jfr");
  const { size } = await stat(recording);
  if (!size || size > 80 * 1024 * 1024)
    throw new Error("Missing or oversized recording");
  const { stdout } = await exec(
    tool("jfr"),
    [
      "print",
      "--json",
      "--stack-depth",
      "12",
      "--events",
      "jdk.MethodTrace,jdk.ExecutionSample",
      recording,
    ],
    {
      signal,
      timeout: 30000,
      maxBuffer: 192 * 1024 * 1024,
      killSignal: "SIGKILL",
    },
  );
  await writeFile(join(directory, "methods.json"), stdout, {
    flag: "wx",
    signal,
  });
  return analyse(
    JSON.parse(stdout),
    protocol.publications,
    result.elapsedMs,
    result,
  );
}

async function runSlot(
  directory: string,
  slot: Slot,
  manifestSha256: string,
  serviceJarHash: string,
  signal: AbortSignal,
) {
  const target = join(directory, slot.id);
  await mkdir(target);
  const files = ["input.json", "process.json", "result.json"];
  await json(join(target, "input.json"), { slot, manifestSha256 });
  let result: Result | undefined;
  try {
    if (slot.kind === "calibration") {
      const fixture = await calibration(shape, signal);
      try {
        await json(join(target, "process.json"), {
          pid: fixture.processId,
          role: "calibration",
        });
        result = await drive(fixture.baseUrl, shape, signal);
      } finally {
        await fixture.close();
      }
    } else {
      const currentJar = await fileHash(
        join(serviceDirectory, "target", "zooglass.jar"),
        async () => signal.throwIfAborted(),
      );
      if (currentJar !== serviceJarHash)
        throw new Error(
          "Prepared service JAR changed since the manifest was frozen",
        );
      const session = await startZooGlassSession({
        configuration: configuration(shape),
        signal,
        javaOptions: protocol.heap,
        startupTimeoutMs: 30000,
        shutdownTimeoutMs: 3000,
      });
      // Start shutdown directly on cancellation even if another awaited operation
      // (for example a recording tool) is still returning. close() is idempotent
      // and escalates an unresponsive owned JVM after its three-second grace.
      const onAbort = () => {
        void session.close().catch(() => {});
      };
      signal.addEventListener("abort", onAbort, { once: true });
      try {
        signal.throwIfAborted();
        if (session.processId === undefined)
          throw new Error("Missing owned service PID");
        await json(join(target, "process.json"), {
          pid: session.processId,
          role: "service",
        });
        const hooks = slot.profiled
          ? await recordingTools(
              session.processId,
              join(target, "settings.jfc"),
              join(target, "methods.jfr"),
              signal,
            )
          : undefined;
        result = await drive(session.baseUrl, shape, session.signal, hooks);
      } finally {
        signal.removeEventListener("abort", onAbort);
        await session.close({ requireOrderly: true });
      }
    }
    signal.throwIfAborted();
    const timing = slot.profiled
      ? await readTiming(target, result, signal)
      : null;
    if (slot.profiled)
      files.push("settings.jfc", "methods.jfr", "methods.json");
    await json(join(target, "result.json"), {
      status: "complete",
      slot,
      result,
      timing,
    });
    await seal(target, files, signal);
    return result;
  } catch (error) {
    await json(join(target, "failure.json"), {
      slot,
      error: String(error),
      result,
    });
    throw error;
  }
}

/** This correction has one frozen invocation. Existing evidence is never resumed or overwritten. */
export async function run(
  output: string,
  conditions: string,
  cancellation: AbortSignal,
) {
  const directory = resolve(output);
  if (/[\s,=]/.test(directory) || !conditions.trim())
    throw new Error(
      "Expected a recording-safe output path and observed host conditions",
    );
  const started = performance.now();
  const work = AbortSignal.any([
    cancellation,
    AbortSignal.timeout(thresholds.workMs),
  ]);
  const deadline = started + thresholds.workMs;
  function checkWork() {
    work.throwIfAborted();
    if (performance.now() >= deadline)
      throw new Error("Measurement work budget expired");
  }
  checkWork();
  await mkdir(directory, { recursive: true });
  // Exclusive permanent claim prevents a second runner or an interrupted invocation
  // from silently reusing the directory and resetting its schedule/time allowance.
  if ((await readdir(directory)).length)
    throw new Error("Correction requires a new empty evidence directory");
  await json(join(directory, "started.json"), {
    utc: new Date().toISOString(),
  });
  const results: Result[] = [];
  let activeSlot: string | undefined;
  try {
    const identity = await executionIdentity(directory, async () =>
      checkWork(),
    );
    const manifest = {
      format: "multicore-measurement-correction/v1",
      shape,
      protocol,
      configuration: configuration(shape),
      slots,
      thresholds,
      cacheLimits,
      identity,
      conditions: hostConditions(conditions),
      cpuIsolation: "not-established",
      expected: {
        receipts: protocol.publications,
        liveFrames: protocol.publications,
        snapshots: protocol.balancedEntities,
      },
    };
    await json(join(directory, "manifest.json"), manifest);
    const fingerprint = await fileHash(join(directory, "manifest.json"));
    for (const slot of slots) {
      checkWork();
      activeSlot = slot.id;
      const signal = AbortSignal.any([
        work,
        AbortSignal.timeout(protocol.deadlineMs),
      ]);
      results.push(
        await runSlot(
          directory,
          slot,
          fingerprint,
          identity.serviceJar,
          signal,
        ),
      );
      signal.throwIfAborted();
      checkWork();
      const comparison = assess(results);
      if (comparison.reasons.length || results.length === slots.length) {
        const report = {
          status: comparison.reasons.length
            ? "inconclusive"
            : "diagnostic-complete",
          elapsedMs: performance.now() - started,
          manifestSha256: fingerprint,
          completed: slots.slice(0, results.length).map((s) => s.id),
          skipped: slots.slice(results.length).map((s) => s.id),
          comparison,
          decision: "The concurrency refactor remains gated.",
        };
        await json(join(directory, "assessment.json"), report);
        return report;
      }
    }
    throw new Error("Missing terminal assessment");
  } catch (error) {
    await json(join(directory, "failure.json"), {
      status: "inconclusive",
      activeSlot,
      completed: results.length,
      error: String(error),
      elapsedMs: performance.now() - started,
    });
    throw error;
  }
}
