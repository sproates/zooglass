import { execFile } from "node:child_process";
import { promisify } from "node:util";
import {
  mkdir,
  readFile,
  writeFile,
  rmdir,
  stat,
  readdir,
  lstat,
} from "node:fs/promises";
import { join, resolve } from "node:path";
import {
  executionIdentity,
  fileHash,
  hostConditions,
} from "../campaign/identity.js";
import { exists, writeRecord, readRecord } from "../campaign/journal-files.js";
import { startZooGlassSession } from "../../service/zooglass-session.js";
import { configuration, protocol, shapes } from "./workload.js";
import { drive } from "./driver.js";
import { calibration } from "./calibration.js";
import { analyse, settings } from "./recording.js";
const exec = promisify(execFile);
const json = (path: string, value: unknown) =>
  writeFile(path, JSON.stringify(value, null, 2) + "\n", { flag: "wx" });
const tool = (name: string) =>
  process.env.JAVA_HOME ? join(process.env.JAVA_HOME, "bin", name) : name;
export const plan = shapes.flatMap((shape) =>
  [false, true].map((profiled) => ({ shape, profiled })),
);

// A checksummed record seals all evidence only after orderly cleanup.
async function evidenceHashes(
  directory: string,
  files: string[],
  signal: AbortSignal,
) {
  const hashes: Record<string, string> = {};
  for (const file of files) {
    const path = join(directory, file);
    if (!(await lstat(path)).isFile())
      throw new Error("Invalid evidence file: " + path);
    hashes[file] = await fileHash(path, async () => signal.throwIfAborted());
  }
  return hashes;
}
async function verifyEvidence(
  directory: string,
  seal: string,
  files: string[],
  signal: AbortSignal,
) {
  const expected = await readRecord<Record<string, string>>(
    join(directory, seal),
  );
  const actual = await evidenceHashes(directory, files, signal);
  if (JSON.stringify(actual) !== JSON.stringify(expected))
    throw new Error("Saved evidence differs: " + seal);
}

/** Six fixed attempts, plus three calibrations. No builds, retry expansion or automated go decision. */
export async function run(
  directory: string,
  conditions: string,
  cancellation: AbortSignal,
) {
  directory = resolve(directory);
  if (/[\s,=]/.test(directory))
    throw new Error(
      "Recording directory must not contain whitespace, comma or equals",
    );
  if (!conditions.trim())
    throw new Error("Observed host conditions are required");
  await mkdir(directory, { recursive: true });
  const lock = join(directory, ".running");
  await mkdir(lock); // Stale ownership requires inspection, never automatic deletion.
  const signal = AbortSignal.any([
    cancellation,
    AbortSignal.timeout(20 * 60 * 1000),
  ]);
  try {
    const identity = await executionIdentity(directory, async () =>
      signal.throwIfAborted(),
    );
    const manifest = {
      format: "multicore-feasibility/v1",
      protocol,
      plan,
      identity,
    };
    const manifestPath = join(directory, "manifest.json");
    try {
      const saved = await readFile(manifestPath, "utf8");
      if (saved !== JSON.stringify(manifest, null, 2) + "\n")
        throw new Error("Resume identity differs from frozen manifest");
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
      if ((await readdir(directory)).some((name) => name !== ".running"))
        throw new Error("New campaign requires an empty output directory", {
          cause: error,
        });
      await json(manifestPath, manifest);
    }
    const manifestSha256 = await fileHash(manifestPath);
    const sessionId = `session-${Date.now()}`;
    const sessionDirectory = join(directory, sessionId);
    await mkdir(sessionDirectory);
    await json(join(sessionDirectory, "host.json"), {
      at: new Date().toISOString(),
      conditions: hostConditions(conditions),
      cpuIsolation: "not-established",
      limitation: "Local diagnostic. No positive host-qualified scaling claim.",
    });
    for (const shape of shapes) {
      signal.throwIfAborted();
      const base = `calibration-${shape}`;
      const file = base + ".json",
        started = base + ".started.json",
        seal = base + ".seal.json";
      if (await exists(join(directory, started))) {
        await verifyEvidence(directory, seal, [started, file], signal);
        const saved = JSON.parse(
          await readFile(join(directory, started), "utf8"),
        );
        if (saved.shape !== shape || saved.manifestSha256 !== manifestSha256)
          throw new Error(
            "Calibration belongs to a different slot or manifest",
          );
        continue;
      }
      await json(join(directory, started), {
        shape,
        session: sessionId,
        manifestSha256,
      });
      try {
        const fixture = await calibration(shape);
        let result;
        try {
          result = await drive(
            fixture.baseUrl,
            shape,
            AbortSignal.any([signal, AbortSignal.timeout(protocol.deadlineMs)]),
          );
        } finally {
          await fixture.close();
        }
        await json(join(directory, file), {
          result,
          limitation:
            "Combined client and fixture in one Node process; full wire shapes and oracle cost. Not service evidence or isolated CPU qualification.",
        });
      } catch (error) {
        if (!(await exists(join(directory, file))))
          await json(join(directory, file), {
            status: "failed",
            error: String(error),
          });
        throw error;
      }
      await writeRecord(
        join(directory, seal),
        await evidenceHashes(directory, [started, file], signal),
      );
    }
    for (const [index, item] of plan.entries()) {
      signal.throwIfAborted();
      const target = join(directory, `attempt-${index + 1}`);
      const files = [
        "input.json",
        "service.json",
        "result.json",
        ...(item.profiled
          ? ["settings.jfc", "methods.jfr", "methods.json"]
          : []),
      ];
      if (await exists(target)) {
        await verifyEvidence(target, "seal.json", files, signal);
        const saved = JSON.parse(
          await readFile(join(target, "input.json"), "utf8"),
        );
        if (
          saved.slot !== index + 1 ||
          saved.manifestSha256 !== manifestSha256 ||
          saved.shape !== item.shape ||
          saved.profiled !== item.profiled
        )
          throw new Error("Attempt belongs to a different slot or manifest");
        continue;
      }
      await mkdir(target);
      await json(join(target, "input.json"), {
        ...item,
        session: sessionId,
        slot: index + 1,
        manifestSha256,
        configuration: configuration(item.shape),
        serviceJar: identity.serviceJar,
      });
      const attemptSignal = AbortSignal.any([
        signal,
        AbortSignal.timeout(protocol.deadlineMs),
      ]);
      const execOptions = {
        signal: attemptSignal,
        timeout: 15000,
        maxBuffer: 1024 * 1024,
      };
      let result: Awaited<ReturnType<typeof drive>> | undefined;
      try {
        const recording = join(target, "methods.jfr"),
          config = join(target, "settings.jfc");
        if (item.profiled) await writeFile(config, settings, { flag: "wx" });
        const session = await startZooGlassSession({
          configuration: configuration(item.shape),
          signal: attemptSignal,
          javaOptions: protocol.heap,
          startupTimeoutMs: 30000,
        });
        try {
          if (session.processId === undefined)
            throw new Error("Missing owned service PID");
          const pid = String(session.processId);
          await json(join(target, "service.json"), {
            pid: session.processId,
            startedUtc: new Date().toISOString(),
          });
          result = await drive(
            session.baseUrl,
            item.shape,
            session.signal,
            item.profiled
              ? {
                  start: async () => {
                    const r = await exec(
                      tool("jcmd"),
                      [
                        pid,
                        "JFR.start",
                        "name=multicore",
                        `settings=${config}`,
                        "maxsize=64m",
                      ],
                      execOptions,
                    );
                    if (!r.stdout.includes("Started recording"))
                      throw new Error("JFR.start failed: " + r.stdout);
                  },
                  end: async () => {
                    const r = await exec(
                      tool("jcmd"),
                      [
                        pid,
                        "JFR.stop",
                        "name=multicore",
                        `filename=${recording}`,
                      ],
                      execOptions,
                    );
                    if (!r.stdout.includes("Stopped recording"))
                      throw new Error("JFR.stop failed: " + r.stdout);
                  },
                }
              : undefined,
          );
        } finally {
          await session.close({ requireOrderly: true });
        }
        let timing = null;
        if (item.profiled) {
          const bytes = await stat(recording);
          if (!bytes.size || bytes.size > 80 * 1024 * 1024)
            throw new Error("Missing or oversized recording");
          const printed = await exec(
            tool("jfr"),
            [
              "print",
              "--json",
              "--events",
              "jdk.MethodTrace,jdk.ExecutionSample",
              recording,
            ],
            {
              signal: attemptSignal,
              timeout: 30000,
              maxBuffer: 48 * 1024 * 1024,
            },
          );
          await writeFile(join(target, "methods.json"), printed.stdout, {
            flag: "wx",
          });
          timing = analyse(
            JSON.parse(printed.stdout),
            protocol.publications,
            result.elapsedMs,
            result,
          );
        }
        attemptSignal.throwIfAborted();
        await json(join(target, "result.json"), {
          status: "complete",
          ...item,
          result,
          timing,
          recordingSha256: item.profiled ? await fileHash(recording) : null,
        });
        await writeRecord(
          join(target, "seal.json"),
          await evidenceHashes(target, files, attemptSignal),
        );
      } catch (error) {
        if (!(await exists(join(target, "result.json"))))
          await json(join(target, "result.json"), {
            status: "failed",
            ...item,
            result,
            error: String(error),
          });
        throw error;
      }
    }
    const comparisons = [];
    for (const [index, shape] of shapes.entries()) {
      const load = async (path: string) =>
        JSON.parse(await readFile(join(directory, path), "utf8"));
      const control = await load(`attempt-${index * 2 + 1}/result.json`);
      const profiled = await load(`attempt-${index * 2 + 2}/result.json`);
      const calibration = await load(`calibration-${shape}.json`);
      comparisons.push({
        shape,
        unprofiledMs: control.result.elapsedMs,
        profiledMs: profiled.result.elapsedMs,
        calibrationMs: calibration.result.elapsedMs,
        calibrationHeadroom:
          control.result.elapsedMs / calibration.result.elapsedMs,
        observerRatio: profiled.result.elapsedMs / control.result.elapsedMs,
        headroomAtLeast2x:
          control.result.elapsedMs / calibration.result.elapsedMs >= 2,
        observerWithin10Percent:
          Math.abs(profiled.result.elapsedMs / control.result.elapsedMs - 1) <=
          0.1,
        calibrationFrameBytes: calibration.result.measuredBytes,
        serviceFrameBytes: control.result.measuredBytes,
        singleKeyReduction: shape === "hot-history" ? 0 : undefined,
        timing: profiled.timing,
      });
    }
    await json(join(sessionDirectory, "assessment.json"), {
      comparisons,
      gate: "no-go-pending-review",
      cpuIsolation: "not-established",
      explanation:
        "No automatic positive gate. Review headroom (minimum 2x), observer effects (maximum 10%), matched method counts and the evaluation-only scenario before any revised decision. Other entity-local work remains unquantified. Inconclusive evidence cannot authorise the next slice.",
    });
    return { directory, comparisons, gate: "no-go-pending-review" };
  } finally {
    await rmdir(lock);
  }
}
