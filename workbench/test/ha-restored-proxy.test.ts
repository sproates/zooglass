import assert from "node:assert/strict";
import { once } from "node:events";
import { get } from "node:https";
import { createServer } from "node:net";
import test from "node:test";
import {
  checkProxyDenial,
  waitForRestoredProxy,
} from "../src/ha-cases/proxy-cases.js";
import type { ProxyHealth } from "../src/ha-fixture/proxy-health.js";

test("restored proxy waits for the owner and standby to finish their real probes", async () => {
  const owner: ProxyHealth = {
    node: "node-b",
    status: "UP",
    checkStatus: "L7OK",
    checkCode: "200",
  };
  const standby: ProxyHealth = {
    node: "node-a",
    status: "DOWN",
    checkStatus: "L7STS",
    checkCode: "503",
  };
  const states: ProxyHealth[][] = [
    [
      standby,
      { ...owner, status: "DOWN", checkStatus: "L6RSP", checkCode: "" },
    ],
    [standby, { ...owner, checkStatus: "INI", checkCode: "" }],
    [
      owner,
      { ...standby, status: "UP", checkStatus: "L7OK", checkCode: "200" },
    ],
    [owner, { ...standby, checkCode: "401" }],
    [
      { ...standby, node: "node-b" },
      { ...owner, node: "node-a" },
    ],
    [owner, standby],
  ];
  let observed = 0;
  await waitForRestoredProxy(
    async () => states[observed++]!,
    owner.node,
    AbortSignal.timeout(2000),
  );
  assert.equal(
    observed,
    states.length,
    "The next fresh TLS connection requires converged backend health",
  );
});

const beforeTls = () =>
  Object.assign(
    new Error(
      "Client network socket disconnected before secure TLS connection was established",
    ),
    { code: "ECONNRESET" },
  );

test("a pre-TLS reset requires fresh proxy health and an empty denial", async (t) => {
  // Close after ClientHello, before a secure channel exists.
  const server = createServer((socket) =>
    socket.once("data", () => socket.end()),
  );
  t.after(() => {
    server.close();
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  assert.ok(address && typeof address === "object");
  const events: string[] = [];
  await checkProxyDenial(
    async () => {
      events.push("request");
      if (events.length === 1) {
        const request = get(`https://127.0.0.1:${address.port}/`, {
          agent: false,
          signal: AbortSignal.timeout(3000),
        });
        await once(request, "response");
        assert.fail("Expected TLS setup to fail");
      }
      return { status: 403, body: "" };
    },
    async () => {
      events.push("health");
    },
  );
  assert.deepEqual(events, ["request", "health", "request"]);
});

test("denial never retries responses, post-handshake resets or certificate failures", async () => {
  for (const result of [
    { status: 200, body: "" },
    { status: 403, body: "private data" },
    { status: 503, body: "" },
    Object.assign(new Error("socket hang up"), { code: "ECONNRESET" }),
    Object.assign(new Error("hostname mismatch"), {
      code: "ERR_TLS_CERT_ALTNAME_INVALID",
    }),
  ]) {
    let attempts = 0;
    await assert.rejects(
      checkProxyDenial(
        async () => {
          attempts++;
          if (result instanceof Error) throw result;
          return result;
        },
        async () => {
          attempts++;
        },
      ),
    );
    assert.equal(attempts, 1);
  }
});

test("a second failed connection or a failed health check ends the denial proof", async () => {
  for (const healthy of [false, true]) {
    let attempts = 0;
    await assert.rejects(
      checkProxyDenial(
        async () => {
          attempts++;
          throw beforeTls();
        },
        async () => {
          if (!healthy) throw new Error("owner unavailable");
        },
      ),
      healthy ? /secure TLS/ : /owner unavailable/,
    );
    assert.equal(attempts, healthy ? 2 : 1);
  }
});
