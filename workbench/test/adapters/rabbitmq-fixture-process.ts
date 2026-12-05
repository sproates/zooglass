import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import type { TestContext } from "node:test";

async function within<T>(work: Promise<T>, ms: number, detail: string) {
  let timer: NodeJS.Timeout | undefined;
  try {
    return await Promise.race([
      work,
      new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error(detail)), ms);
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

export class RabbitFixtureCleanup {
  private readonly tasks: (() => Promise<void>)[] = [];
  private readonly acquisitions = new Set<Promise<void>>();
  private drained = false;
  readonly signal: AbortSignal;

  constructor(t: Pick<TestContext, "after" | "signal">) {
    const ending = new AbortController();
    this.signal = AbortSignal.any([t.signal, ending.signal]);
    t.after(async () => {
      ending.abort(new Error("RabbitMQ fixture teardown started"));
      const errors: unknown[] = [];
      // A cancelled startup may still be releasing its process or registering its last
      // resource. Let acquisition settle before closing its supporting files and broker.
      try {
        await within(
          Promise.all(this.acquisitions),
          75000,
          "Fixture acquisition did not settle",
        );
      } catch (error) {
        errors.push(error);
      }
      while (this.tasks.length > 0) {
        const task = this.tasks.pop()!;
        try {
          await task();
        } catch (error) {
          errors.push(error);
        }
      }
      this.drained = true;
      if (errors.length > 0)
        throw new AggregateError(errors, "RabbitMQ fixture cleanup failed");
    });
  }

  async acquiring<T>(start: () => Promise<T>): Promise<T> {
    this.signal.throwIfAborted();
    let finish!: () => void;
    const settled = new Promise<void>((resolve) => {
      finish = resolve;
    });
    this.acquisitions.add(settled);
    try {
      const value = await start();
      this.signal.throwIfAborted();
      return value;
    } finally {
      finish();
      this.acquisitions.delete(settled);
    }
  }

  after(clean: () => void | Promise<void>, timeoutMs = 30000) {
    const task = () =>
      within(
        Promise.resolve().then(clean),
        timeoutMs,
        "Fixture cleanup deadline",
      );
    if (this.drained) return task();
    this.tasks.push(task);
  }
}

interface BrokerMetadata {
  amqpPort: number;
  managementPort: number;
  directory: string;
  caSha256: string;
  password: string;
  adminPassword: string;
}

export async function startRecoveryBroker(
  cleanup: RabbitFixtureCleanup,
  script: string,
  args: string[] = [],
) {
  cleanup.signal.throwIfAborted();
  const broker = spawn("python3", [script, ...args]);
  let errors = "";
  broker.stderr.on("data", (b) => {
    errors = (errors + b.toString()).slice(-8192);
  });
  const done = once(broker, "close");
  const terminate = () => {
    broker.kill("SIGTERM");
  };
  cleanup.signal.addEventListener("abort", terminate, { once: true });
  // Normal teardown closes stdin. During startup an abort must also interrupt the
  // handshake, otherwise cleanup would wait on the process it needs to close.
  broker.stdin.on("error", () => {}); // A failed startup can close stdin before cleanup runs.
  cleanup.after(async () => {
    broker.stdin.end();
    try {
      const [code] = await within(done, 45000, "Broker cleanup deadline");
      assert.equal(code, 0, errors);
    } catch (error) {
      if (
        broker.exitCode === null &&
        broker.signalCode === null &&
        broker.pid !== undefined
      ) {
        broker.kill("SIGTERM");
        try {
          await within(done, 45000, "Broker SIGTERM cleanup deadline");
        } catch {
          broker.kill("SIGKILL");
          await within(done, 5000, "Broker failed to exit");
        }
      }
      throw error;
    }
  }, 100000);

  let text = "";
  const handshake = new Promise<BrokerMetadata>((resolve, reject) => {
    const receive = (b: Buffer) => {
      text += b.toString("utf8");
      if (text.length > 8192 || text.includes("\n")) {
        broker.stdout.off("data", receive);
        broker.stdout.resume();
        try {
          assert.ok(text.length <= 8192);
          resolve(JSON.parse(text) as BrokerMetadata);
        } catch {
          reject(new Error("Invalid broker fixture handshake"));
        }
      }
    };
    broker.stdout.on("data", receive);
    done.then(
      () => reject(new Error("Broker exited before startup: " + errors)),
      reject,
    );
  });
  try {
    return await within(handshake, 75000, "Broker startup deadline");
  } catch (error) {
    broker.kill("SIGTERM");
    throw error;
  } finally {
    cleanup.signal.removeEventListener("abort", terminate);
  }
}
