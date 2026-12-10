import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { copyFile, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { isAbsolute, join } from "node:path";
import test from "node:test";
import { setTimeout as delay } from "node:timers/promises";
import { WebSocket, type ClientOptions } from "ws";
import {
  startZooGlassSession,
  type ZooGlassSession,
} from "../../src/service/zooglass-session.js";
import { protectedAuthority } from "../browser/support/protected-authority.js";

type Message = {
  type?: string;
  status?: string;
  data?: { position?: { sequence: number } };
};
const digest = async (path: string) =>
  createHash("sha256")
    .update(await readFile(path))
    .digest("hex");

function waitForMessage(
  socket: WebSocket,
  messages: Message[],
  predicate: (value: Message) => boolean,
) {
  const existing = messages.find(predicate);
  if (existing) return Promise.resolve(existing);
  return new Promise<Message>((resolve, reject) => {
    const cleanup = () => {
      clearTimeout(timeout);
      socket.off("message", received);
      socket.off("close", closed);
    };
    const received = () => {
      const value = messages.find(predicate);
      if (value) {
        cleanup();
        resolve(value);
      }
    };
    const closed = () => {
      cleanup();
      reject(new Error("Viewer closed before expected message"));
    };
    const timeout = setTimeout(() => {
      cleanup();
      reject(new Error("Expected message not received"));
    }, 5000);
    socket.on("message", received);
    socket.on("close", closed);
  });
}

async function deniedHandshake(url: string, options: ClientOptions) {
  const socket = new WebSocket(url, options);
  socket.on("error", () => {});
  try {
    const [request, response] = await once(socket, "unexpected-response", {
      signal: AbortSignal.timeout(5000),
    });
    request.destroy();
    response.resume();
    assert.equal(response.statusCode, 403);
  } finally {
    socket.terminate();
  }
}

test(
  "extracted release JAR enforces protected operator and TLS viewer access",
  { timeout: 90000 },
  async (t) => {
    const previousSelector = process.env.ZOOGLASS_HA_FAULT_AGENT_DIRECTORY;
    const fixtureSelector = join(tmpdir(), "release-fixture-agent-selector");
    process.env.ZOOGLASS_HA_FAULT_AGENT_DIRECTORY = fixtureSelector;
    t.after(() => {
      assert.equal(
        process.env.ZOOGLASS_HA_FAULT_AGENT_DIRECTORY,
        fixtureSelector,
      );
      if (previousSelector === undefined)
        delete process.env.ZOOGLASS_HA_FAULT_AGENT_DIRECTORY;
      else process.env.ZOOGLASS_HA_FAULT_AGENT_DIRECTORY = previousSelector;
    });
    const candidate = process.env.ZOOGLASS_RELEASE_JAR;
    const pin = process.env.ZOOGLASS_RELEASE_JAR_SHA256;
    assert.ok(
      candidate && isAbsolute(candidate),
      "ZOOGLASS_RELEASE_JAR must name an extracted candidate, never a fallback build",
    );
    assert.match(
      pin ?? "",
      /^[0-9a-f]{64}$/,
      "ZOOGLASS_RELEASE_JAR_SHA256 is required",
    );
    assert.equal(await digest(candidate), pin);
    const directory = await mkdtemp(
      join(tmpdir(), "zooglass-protected-release-"),
    );
    const copied = join(directory, "target/zooglass.jar");
    const owned: { service?: ZooGlassSession } = {};
    const sockets: WebSocket[] = [];
    t.after(async () => {
      try {
        for (const socket of sockets) socket.terminate();
        await owned.service?.close({ requireOrderly: true });
        assert.equal(
          await digest(candidate),
          pin,
          "Original candidate changed",
        );
        assert.equal(await digest(copied), pin, "Executed candidate changed");
      } finally {
        await rm(directory, { recursive: true, force: true });
      }
    });
    await mkdir(join(directory, "target"));
    await copyFile(candidate, copied);
    assert.equal(await digest(copied), pin);
    const authority = await protectedAuthority(t);
    const ca = await readFile(authority.certificate);
    const token = "release-fixture-operator-token-at-least-32-characters";
    const service = await startZooGlassSession({
      serviceDirectory: directory,
      views: [
        {
          id: "positions",
          fields: { position: [{ sourceId: "gps", type: "position" }] },
        },
      ],
      protectedAccess: {
        keyStore: authority.store,
        keyStorePassword: authority.password,
        trustStore: authority.trustStore,
        trustStorePassword: authority.password,
        tenant: "acceptance",
        policyUrl: authority.origin + "/policy",
        serviceToken: authority.serviceToken,
        origin: authority.origin,
        operatorPort: 0,
        operatorToken: token,
      },
    });
    owned.service = service;
    assert.ok(service.operatorBaseUrl);
    const health = service.operatorBaseUrl + "/actuator/health";
    assert.equal(
      (await fetch(health, { headers: { Authorization: `Bearer ${token}` } }))
        .status,
      200,
    );
    const deniedHeaders: Record<string, string>[] = [
      {},
      { Authorization: "Bearer wrong-credential" },
    ];
    for (const headers of deniedHeaders)
      assert.equal((await fetch(health, { headers })).status, 403);
    const sourceUrl =
      service.operatorBaseUrl.replace("http:", "ws:") + "/events";
    await deniedHandshake(sourceUrl, {
      headers: { Authorization: "Bearer wrong-credential" },
    });
    const source = new WebSocket(sourceUrl, {
      headers: { Authorization: `Bearer ${token}` },
    });
    sockets.push(source);
    await once(source, "open", { signal: AbortSignal.timeout(5000) });
    let sequence = 0;
    async function publish() {
      const receipt = once(source, "message", {
        signal: AbortSignal.timeout(5000),
      });
      source.send(
        JSON.stringify({
          sourceId: "gps",
          epoch: "run",
          sourceEntityId: "car-17",
          publicationSequence: ++sequence,
          type: "position",
          payload: { sequence },
        }),
      );
      assert.equal(JSON.parse((await receipt)[0].toString()).status, "applied");
    }
    const viewerUrl = service.baseUrl.replace("https:", "wss:") + "/views/live";
    async function viewer(credential: string) {
      const socket = new WebSocket(viewerUrl, {
        ca,
        origin: authority.origin,
        headers: { Authorization: `Bearer ${credential}` },
      });
      sockets.push(socket);
      const messages: Message[] = [];
      socket.on("message", (value) =>
        messages.push(JSON.parse(value.toString())),
      );
      await once(socket, "open", { signal: AbortSignal.timeout(5000) });
      socket.send(
        JSON.stringify({
          action: "subscribe",
          viewId: "positions",
          entityId: "car-17",
        }),
      );
      await waitForMessage(
        socket,
        messages,
        (value) => value.type === "subscribed",
      );
      return {
        socket,
        messages,
        position: (expected: number) =>
          waitForMessage(
            socket,
            messages,
            (value) =>
              value.type === "view-update" &&
              value.data?.position?.sequence === expected,
          ),
      };
    }
    await publish();
    const healthy = await viewer("healthy");
    await healthy.position(1);
    for (const failure of ["deny", "unavailable"] as const) {
      authority.failures.delete("viewer");
      const observed = await viewer("viewer");
      await observed.position(sequence);
      await publish();
      await observed.position(sequence);
      await healthy.position(sequence);
      const closed = once(observed.socket, "close", {
        signal: AbortSignal.timeout(5000),
      });
      authority.failures.set("viewer", failure);
      // Exercise renewal while the source is active; existing grants remain valid
      // until revalidation. The required boundary is revocation, not wall-clock timing.
      let reporting = true;
      const publications = (async () => {
        while (reporting) {
          await publish();
          await healthy.position(sequence);
          await delay(25);
        }
      })();
      void publications.catch(() => {});
      try {
        assert.equal(
          (await closed)[0],
          1008,
          `${failure} must revoke the existing connection`,
        );
      } finally {
        reporting = false;
        await publications;
      }
      const receivedAtRevocation = observed.messages.length;
      await publish();
      await healthy.position(sequence);
      assert.equal(
        observed.messages.length,
        receivedAtRevocation,
        "Revoked viewer received no further publication",
      );
      assert.ok(
        authority.decisions.some(
          (decision) =>
            decision.credential === "viewer" &&
            decision.operation !== "authenticate",
        ),
      );
    }
    authority.failures.set("viewer", "deny");
    await deniedHandshake(viewerUrl, {
      ca,
      origin: authority.origin,
      headers: { Authorization: "Bearer viewer" },
    });
    for (const socket of sockets) socket.terminate();
    await service.close({ requireOrderly: true });
    assert.equal(service.signal.aborted, true);
    assert.throws(() => process.kill(service.processId!, 0), { code: "ESRCH" });
    assert.equal(await digest(candidate), pin);
    assert.equal(await digest(copied), pin);
  },
);
