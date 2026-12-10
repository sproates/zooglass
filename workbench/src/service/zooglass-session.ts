import { javaServiceEnvironment } from "./java-environment.js";
import { spawn, execFile, type ChildProcess } from "node:child_process";
import { access, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { join, isAbsolute } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath, pathToFileURL } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import {
  protectedSessionConfiguration,
  type ProtectedSessionSettings,
} from "./protected-session.js";
import type { RuntimeConfiguration } from "./runtime-contract.js";
import { runtimeConfiguration } from "./runtime-configuration.js";
import type { ScenarioSource, ScenarioView } from "../scenario/scenario.js";
import { OperatorPortDiscovery } from "./operator-port.js";

export interface ZooGlassSession {
  baseUrl: string;
  /** Bound protected operator listener; absent for unprotected sessions. */
  operatorBaseUrl?: string;
  processId?: number;
  /** Aborted on caller cancellation, shutdown, or unexpected service exit. */
  signal: AbortSignal;
  /** Strict callers reject forced, unsuccessful, or pre-existing exits after cleanup. */
  close(options?: { requireOrderly?: boolean }): Promise<void>;
}

export interface ZooGlassSessionOptions {
  configuration?: RuntimeConfiguration;
  /** Copy exact bytes; exclusive with typed/generated configuration and protected access. */
  runtimeConfigurationPath?: string;
  /** Caller-owned absolute path; typed SQLite configurations otherwise use owned storage. */
  databasePath?: string;
  views?: ScenarioView[];
  sources?: ScenarioSource[];
  signal?: AbortSignal;
  serviceDirectory?: string;
  /** Override the Java executable for process-ownership fixtures. */
  javaExecutable?: string;
  /** Keep campaign ownership alive until the service exits. POSIX only. */
  inheritedLockFd?: number;
  javaOptions?: string[];
  startupTimeoutMs?: number;
  shutdownTimeoutMs?: number;
  protectedAccess?: ProtectedSessionSettings;
}

/** Start one owned service. A failed start cleans up before rejecting. */
export async function startZooGlassSession(
  options: ZooGlassSessionOptions = {},
): Promise<ZooGlassSession> {
  if (
    options.configuration !== undefined &&
    (options.views !== undefined || options.sources !== undefined)
  ) {
    throw new Error("Use configuration or scenario views/sources, not both.");
  }
  if (
    options.runtimeConfigurationPath !== undefined &&
    (options.configuration !== undefined ||
      options.views !== undefined ||
      options.sources !== undefined ||
      options.protectedAccess !== undefined)
  ) {
    throw new Error(
      "runtimeConfigurationPath cannot be combined with configuration, views, sources or protectedAccess.",
    );
  }
  if (options.databasePath !== undefined && !isAbsolute(options.databasePath)) {
    throw new Error("Database path must be absolute.");
  }
  if (
    options.inheritedLockFd !== undefined &&
    (process.platform === "win32" ||
      !Number.isSafeInteger(options.inheritedLockFd) ||
      options.inheritedLockFd < 3)
  )
    throw new Error("Invalid inherited campaign lock");
  const controller = new AbortController();
  const signal = options.signal
    ? AbortSignal.any([controller.signal, options.signal])
    : controller.signal;
  let configDirectory: string | undefined;
  let child: ChildProcess | undefined;
  let stopped: Promise<void> = Promise.resolve();
  let finished = false;
  let exited = false;
  let termination:
    { code: number | null; signal: NodeJS.Signals | null } | undefined;
  let requestedWhileRunning = false;
  let forced = false;
  let closing: Promise<void> | undefined;

  const cleanup = (): Promise<void> => {
    if (closing) {
      return closing;
    }

    controller.abort(new Error("ZooGlass session closed."));
    closing = (async () => {
      try {
        if (child?.pid !== undefined && !finished) {
          const ownedChild = child;
          const pid = child.pid;
          requestedWhileRunning =
            !exited &&
            ownedChild.exitCode == null &&
            ownedChild.signalCode == null;

          const terminate = async (force: boolean) => {
            if (process.platform === "win32") {
              // Windows has no POSIX process groups; terminate the JVM process tree.
              await new Promise<void>((resolve, reject) => {
                execFile(
                  "taskkill",
                  ["/PID", String(pid), "/T", ...(force ? ["/F"] : [])],
                  (error) => {
                    if (error && !force) requestedWhileRunning = false;
                    // Some console processes refuse non-forced taskkill.
                    // Still allow the grace period and forced fallback.
                    if (error && force && !finished) {
                      reject(error);
                    } else {
                      resolve();
                    }
                  },
                );
              });
            } else {
              try {
                process.kill(-pid, force ? "SIGKILL" : "SIGTERM");
              } catch (error) {
                if ((error as NodeJS.ErrnoException).code !== "ESRCH") {
                  throw error;
                }

                const sent = ownedChild.kill(force ? "SIGKILL" : "SIGTERM");
                if (!force && !sent) requestedWhileRunning = false;
              }
            }
          };

          await terminate(false);

          const timer = new AbortController();

          try {
            const result = await Promise.race([
              stopped.then(() => "stopped"),
              delay(options.shutdownTimeoutMs ?? 5_000, "timeout", {
                signal: timer.signal,
              }),
            ]);

            if (result === "timeout") {
              forced = true;
              await terminate(true);
            }

            // Wait for close, including inherited output streams, after escalation too.
            await stopped;
          } finally {
            timer.abort();
          }
        } else {
          await stopped;
        }
      } finally {
        if (configDirectory !== undefined) {
          await rm(configDirectory, { recursive: true, force: true });
        }
      }
    })();

    return closing;
  };

  const close = (
    closeOptions: { requireOrderly?: boolean } = {},
  ): Promise<void> => {
    const completed = cleanup();
    if (!closeOptions.requireOrderly) return completed;
    // Check the retained outcome per caller: an earlier ordinary close cannot hide
    // escalation, and a strict rejection must not poison ordinary cleanup callers.
    return completed.then(() => {
      if (forced)
        throw new Error(
          "Orderly shutdown required; forced termination was necessary.",
        );
      if (!requestedWhileRunning)
        throw new Error(
          "Orderly shutdown required; process already exited or graceful request failed.",
        );
      const accepted =
        termination !== undefined &&
        ((termination.code === 0 && termination.signal === null) ||
          (process.platform !== "win32" &&
            ((termination.code === 143 && termination.signal === null) ||
              (termination.code === null &&
                termination.signal === "SIGTERM"))));
      if (!accepted)
        throw new Error(
          `Orderly shutdown required; process exited with ${termination?.signal ?? `code ${termination?.code ?? "unknown"}`}.`,
        );
    });
  };

  try {
    signal.throwIfAborted();
    const explicitConfiguration =
      options.runtimeConfigurationPath === undefined
        ? undefined
        : await readFile(options.runtimeConfigurationPath);

    const serviceDirectory =
      options.serviceDirectory ??
      fileURLToPath(new URL("../../../zooglass/", import.meta.url));
    const artifact = join(serviceDirectory, "target", "zooglass.jar");

    try {
      await access(artifact);
    } catch (error) {
      throw new Error(
        `ZooGlass application is not available at ${artifact}. Run npm run prepare:service from workbench before starting sessions; rebuild after Java changes.`,
        { cause: error },
      );
    }

    configDirectory = await mkdtemp(join(tmpdir(), "zooglass-workbench-"));
    const portFile = join(configDirectory, "service.port");
    let configLocation: string | undefined;

    if (explicitConfiguration !== undefined) {
      const configPath = join(configDirectory, "runtime.json");
      await writeFile(configPath, explicitConfiguration);
      configLocation = pathToFileURL(configPath).href;
    } else if (
      options.configuration !== undefined ||
      options.views !== undefined
    ) {
      const configPath = join(configDirectory, "views.json");

      await writeFile(
        configPath,
        JSON.stringify(
          options.configuration ??
            runtimeConfiguration(options.views!, options.sources),
        ),
      );
      configLocation = pathToFileURL(configPath).href;
    }

    signal.throwIfAborted();

    const java =
      options.javaExecutable ??
      (process.env.JAVA_HOME
        ? join(
            process.env.JAVA_HOME,
            "bin",
            process.platform === "win32" ? "java.exe" : "java",
          )
        : "java");
    const protectedAccess = options.protectedAccess;
    const args = [
      ...(options.javaOptions ?? []),
      ...(protectedAccess
        ? [
            `-Djavax.net.ssl.trustStore=${protectedAccess.trustStore}`,
            `-Djavax.net.ssl.trustStorePassword=${protectedAccess.trustStorePassword}`,
          ]
        : []),
      `-DPORTFILE=${portFile}`,
      "-jar",
      artifact,
      "--server.address=127.0.0.1",
      "--server.port=0",
      "--zooglass.report-port=true",
      ...(options.configuration?.storage === "sqlite" ||
      options.databasePath !== undefined
        ? [
            `--zooglass.database=${options.databasePath ?? join(configDirectory, "state.sqlite")}`,
          ]
        : []),
    ];

    const startedChild = spawn(java, args, {
      cwd: serviceDirectory,
      stdio:
        options.inheritedLockFd === undefined
          ? ["ignore", "pipe", "pipe"]
          : ["ignore", "pipe", "pipe", options.inheritedLockFd],
      shell: false,
      detached: process.platform !== "win32",
      env: {
        ...javaServiceEnvironment(),
        ...(protectedAccess
          ? {
              SPRING_APPLICATION_JSON: JSON.stringify(
                protectedSessionConfiguration(protectedAccess),
              ),
            }
          : {}),
        ...(configLocation === undefined
          ? {}
          : { ZOOGLASS_CONFIG: configLocation }),
      },
    });
    child = startedChild;
    stopped = new Promise((resolve) => {
      startedChild.once("error", (error) => controller.abort(error));
      startedChild.once("exit", (code, terminationSignal) => {
        exited = true;
        controller.abort(
          new Error(
            `ZooGlass exited with ${terminationSignal ?? `code ${code}`}.`,
          ),
        );
      });
      startedChild.once("close", (code, terminationSignal) => {
        finished = true;
        termination = { code, signal: terminationSignal };
        controller.abort(
          new Error(
            `ZooGlass exited with ${terminationSignal ?? `code ${code}`}.`,
          ),
        );
        resolve();
      });
    });
    const operatorDiscovery = new OperatorPortDiscovery();
    child.stdout?.on("data", (chunk: Buffer) => {
      if (protectedAccess?.operatorPort === 0)
        operatorDiscovery.accept(chunk.toString());
      process.stdout.write(`[ZooGlass] ${chunk.toString()}`);
    });
    child.stderr?.on("data", (chunk: Buffer) =>
      process.stderr.write(`[ZooGlass] ${chunk.toString()}`),
    );

    let baseUrl: string | undefined;
    const timeoutMs = options.startupTimeoutMs ?? 60_000;
    const deadline = Date.now() + timeoutMs;

    while (Date.now() < deadline) {
      signal.throwIfAborted();

      try {
        if (!baseUrl) {
          const port = Number(await readFile(portFile, "utf8"));
          if (!Number.isInteger(port) || port < 1 || port > 65535) {
            throw new Error("Waiting for ZooGlass to report its bound port.");
          }
          baseUrl = protectedAccess
            ? `https://localhost:${port}`
            : `http://127.0.0.1:${port}`;
        }
        const operatorPort =
          protectedAccess?.operatorPort === 0
            ? operatorDiscovery.port
            : protectedAccess?.operatorPort;
        if (protectedAccess && operatorPort === undefined)
          throw new Error("Waiting for ZooGlass to report its operator port.");
        const operatorBaseUrl = protectedAccess
          ? `http://127.0.0.1:${operatorPort}`
          : undefined;
        const healthUrl = `${operatorBaseUrl ?? baseUrl}/actuator/health`;
        const response = await fetch(healthUrl, {
          ...(protectedAccess
            ? {
                headers: {
                  Authorization: `Bearer ${protectedAccess.operatorToken}`,
                },
              }
            : {}),
          signal: AbortSignal.any([signal, AbortSignal.timeout(1_000)]),
        });

        if (response.ok) {
          signal.throwIfAborted();
          return {
            baseUrl,
            ...(operatorBaseUrl ? { operatorBaseUrl } : {}),
            signal,
            close,
            processId: startedChild.pid,
          };
        }
      } catch {
        signal.throwIfAborted();
      }

      await delay(250, undefined, { signal });
    }
    throw new Error(`ZooGlass did not become healthy within ${timeoutMs}ms.`);
  } catch (error) {
    await close();
    throw error;
  }
}
