import assert from "node:assert/strict";
import { once } from "node:events";
import { connect, createServer, type Socket } from "node:net";
import type { TestContext } from "node:test";

/** Kafka length-prefixed frames; only the fixed request/correlation headers are inspected. */
export class KafkaFrames {
  private pending = Buffer.alloc(0);
  constructor(private readonly accept: (frame: Buffer) => void) {}

  push(chunk: Buffer) {
    this.pending = Buffer.concat([this.pending, chunk]);
    while (this.pending.length >= 4) {
      const size = this.pending.readInt32BE(0);
      assert.ok(
        size >= 4 && size <= 1024 * 1024,
        "Kafka fixture frame exceeds bound",
      );
      if (this.pending.length < size + 4) break;
      const frame = this.pending.subarray(0, size + 4);
      this.pending = this.pending.subarray(size + 4);
      this.accept(frame);
    }
  }
}

export type CheckpointFault = "before-commit" | "lost-response";

/** One armed fault episode, with response correlation scoped to each connection. */
export class CheckpointGate {
  private forwarded = false;
  constructor(
    private readonly mode: CheckpointFault,
    private readonly witnessed: () => void,
  ) {}

  connection() {
    const correlations = new Set<number>();
    return {
      request: (frame: Buffer) => {
        assert.ok(frame.length >= 12, "Truncated Kafka request header");
        if (frame.readInt16BE(4) !== 8) return true; // OffsetCommit API key
        if (this.mode === "before-commit") {
          this.witnessed();
          return false;
        }
        // Never let a retry escape the selected loss, including on a new connection.
        if (this.forwarded) return false;
        this.forwarded = true;
        correlations.add(frame.readInt32BE(8));
        return true;
      },
      response: (frame: Buffer) => {
        if (!correlations.delete(frame.readInt32BE(4))) return true;
        this.witnessed();
        return false;
      },
    };
  }
}

export async function checkpointRelay(t: TestContext) {
  let upstreamPort: number | undefined;
  let gate: CheckpointGate | undefined;
  let faultFailure: unknown;
  const sockets = new Set<Socket>();
  const server = createServer((downstream) => {
    assert.ok(
      upstreamPort,
      "Broker target must be configured before clients connect",
    );
    const upstream = connect(upstreamPort, "127.0.0.1");
    const selected = gate?.connection();
    for (const socket of [upstream, downstream]) sockets.add(socket);
    const close = () => {
      upstream.destroy();
      downstream.destroy();
      sockets.delete(upstream);
      sockets.delete(downstream);
    };
    upstream.on("error", close);
    downstream.on("error", close);
    upstream.on("close", close);
    downstream.on("close", close);
    const pipe = (
      from: Socket,
      to: Socket,
      allow: (frame: Buffer) => boolean,
    ) => {
      const frames = new KafkaFrames((frame) => {
        if (allow(frame)) {
          assert.ok(
            to.writableLength + frame.length <= 2 * 1024 * 1024,
            "Relay write queue exceeds bound",
          );
          if (!to.write(frame)) from.pause();
        }
      });
      to.on("drain", () => from.resume());
      from.on("data", (chunk) => {
        try {
          frames.push(chunk);
        } catch (error) {
          faultFailure = error;
          close();
        }
      });
    };
    pipe(downstream, upstream, (frame) => selected?.request(frame) ?? true);
    pipe(upstream, downstream, (frame) => selected?.response(frame) ?? true);
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  assert.ok(address && typeof address !== "string");
  t.after(async () => {
    for (const socket of sockets) socket.destroy();
    await new Promise<void>((resolve) => server.close(() => resolve()));
    assert.equal(faultFailure, undefined);
  });
  return {
    port: address.port,
    target(bootstrap: string) {
      upstreamPort = Number(bootstrap.split(":")[1]);
    },
    arm(mode: CheckpointFault) {
      let resolve!: () => void;
      const observed = new Promise<void>((done) => {
        resolve = done;
      });
      gate = new CheckpointGate(mode, resolve);
      return observed;
    },
    disarm() {
      gate = undefined;
    },
  };
}
