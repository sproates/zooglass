import { spawn } from "node:child_process";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { save } from "./evidence.js";
import { limits } from "./protocol.js";

export async function processSlot(
  args: string[],
  directory: string,
  timeoutMs: number,
  signal: AbortSignal,
  executable = "java",
) {
  signal.throwIfAborted();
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
    if (bytes > limits.logBytes) terminate();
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
      `Comparison process failed: ${launchError ?? result.signal ?? result.code}`,
    );
}
