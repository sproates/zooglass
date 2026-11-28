import { fork } from "node:child_process";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import type { Shape } from "./workload.js";

/** An owned process keeps fixture construction/encoding off the client event loop. */
export async function calibration(
  shape: Shape,
  signal = new AbortController().signal,
) {
  signal.throwIfAborted();
  const extension = import.meta.url.endsWith(".ts") ? "ts" : "js";
  const child = fork(
    fileURLToPath(
      new URL(`./calibration-worker.${extension}`, import.meta.url),
    ),
    [shape],
    {
      stdio: ["ignore", "ignore", "pipe", "ipc"],
      execArgv: extension === "ts" ? ["--import", "tsx"] : [],
    },
  );
  let exitCode: number | null = null;
  let childFailure: Error | undefined;
  child.on("error", (error) => {
    childFailure ??= error;
  });
  let exited = false,
    stderr = "",
    closing: Promise<void> | undefined;
  const finished = new Promise<void>((resolve) => {
    // A process error (for example a failed signal) does not imply termination.
    // 'close' follows exit or a failed spawn, after the child's pipes are closed.
    child.once("close", (code) => {
      exitCode = code;
      exited = true;
      resolve();
    });
  });
  child.stderr?.on("data", (data) => {
    stderr = (stderr + String(data)).slice(-16384);
  });
  const close = (): Promise<void> => {
    if (closing) return closing;
    closing = (async () => {
      signal.removeEventListener("abort", onAbort);
      const alreadyExited = exited;
      if (!exited && child.connected) child.send("close", () => {});
      await Promise.race([finished, delay(1000, undefined, { ref: false })]);
      if (!exited) child.kill("SIGTERM");
      await Promise.race([finished, delay(1000, undefined, { ref: false })]);
      if (!exited) child.kill("SIGKILL");
      await Promise.race([finished, delay(1000, undefined, { ref: false })]);
      if (!exited) throw new Error("Calibration child failed to exit");
      if (alreadyExited || exitCode !== 0 || childFailure)
        throw new Error("Calibration child exited unexpectedly: " + stderr, {
          cause: childFailure,
        });
    })();
    return closing;
  };
  const onAbort = () => {
    void close().catch(() => {});
  };
  signal.addEventListener("abort", onAbort, { once: true });
  try {
    const baseUrl = await new Promise<string>((resolve, reject) => {
      const cleanup = () => {
        clearTimeout(timeout);
        signal.removeEventListener("abort", abort);
        child.off("error", fail);
        child.off("exit", exitedEarly);
        child.off("message", ready);
      };
      const fail = (error: unknown) => {
        cleanup();
        reject(error);
      };
      const abort = () => fail(signal.reason);
      const exitedEarly = () =>
        fail(new Error("Calibration child exited: " + stderr));
      const ready = (message: unknown) => {
        const value = message as { type?: string; baseUrl?: string };
        if (
          value.type !== "ready" ||
          !/^http:\/\/127\.0\.0\.1:\d+$/.test(value.baseUrl ?? "")
        ) {
          fail(new Error("Invalid calibration handshake"));
        } else {
          cleanup();
          resolve(value.baseUrl!);
        }
      };
      const timeout = setTimeout(
        () => fail(new Error("Calibration startup deadline")),
        10000,
      );
      child.once("error", fail);
      child.once("exit", exitedEarly);
      child.once("message", ready);
      signal.addEventListener("abort", abort, { once: true });
      if (signal.aborted) abort();
    });
    signal.throwIfAborted();
    return { baseUrl, processId: child.pid!, close };
  } catch (error) {
    try {
      await close();
    } catch (cleanup) {
      throw new AggregateError(
        [error, cleanup],
        "Calibration startup and cleanup failed",
        { cause: cleanup },
      );
    }
    throw error;
  }
}
