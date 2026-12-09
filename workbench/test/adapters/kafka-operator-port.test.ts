import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:net";
import test from "node:test";
import { startZooGlassSession } from "../../src/service/zooglass-session.js";
import { protectedAuthority } from "../browser/support/protected-authority.js";

// Uses the same prepared JAR and protected listener as the Kafka acceptance fixtures.
test(
  "protected operator allocation uses a live listener and preserves occupied-port failure",
  { timeout: 90000 },
  async (t) => {
    const authority = await protectedAuthority(t);
    const protectedAccess = {
      keyStore: authority.store,
      keyStorePassword: authority.password,
      trustStore: authority.trustStore,
      trustStorePassword: authority.password,
      tenant: "acceptance",
      policyUrl: authority.origin + "/policy",
      serviceToken: authority.serviceToken,
      origin: authority.origin,
      operatorPort: 0,
      operatorToken: "fixture-operator-token-at-least-32-characters",
    };
    const session = await startZooGlassSession({
      views: [
        {
          id: "view",
          fields: { value: [{ sourceId: "gps", type: "position" }] },
        },
      ],
      protectedAccess,
    });
    t.after(() => session.close());
    const operatorPort = Number(new URL(session.operatorBaseUrl!).port);
    assert.ok(operatorPort > 0);
    assert.notEqual(operatorPort, Number(new URL(session.baseUrl).port));
    const response = await fetch(
      session.operatorBaseUrl! + "/actuator/health",
      {
        headers: { Authorization: `Bearer ${protectedAccess.operatorToken}` },
      },
    );
    assert.equal(response.status, 200);
    await session.close({ requireOrderly: true });

    // Hold a real socket throughout startup; an explicit port must fail, not retry elsewhere.
    const occupied = createServer();
    occupied.listen(0, "127.0.0.1");
    await once(occupied, "listening");
    t.after(
      () => new Promise<void>((resolve) => occupied.close(() => resolve())),
    );
    const address = occupied.address();
    assert.ok(address && typeof address !== "string");
    await assert.rejects(
      startZooGlassSession({
        views: [
          {
            id: "view",
            fields: { value: [{ sourceId: "gps", type: "position" }] },
          },
        ],
        protectedAccess: { ...protectedAccess, operatorPort: address.port },
        startupTimeoutMs: 30000,
      }),
      /aborted|ZooGlass exited/,
    );
  },
);
