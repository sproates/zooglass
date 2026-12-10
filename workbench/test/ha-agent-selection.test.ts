import assert from "node:assert/strict";
import test from "node:test";
import { faultAgentSelection } from "../src/ha-cases/prepared.js";

const service = { path: "/candidate/service.jar", sha256: "a".repeat(64) };

test("candidate HA agent selection cannot discover a default snapshot agent", () => {
  assert.equal(
    faultAgentSelection(service, { ZOOGLASS_RELEASE_JAR: service.path }),
    undefined,
  );
  assert.equal(
    faultAgentSelection(service, {
      ZOOGLASS_RELEASE_JAR_SHA256: service.sha256,
    }),
    undefined,
  );
  assert.equal(faultAgentSelection(service, {})?.explicit, false);
  assert.throws(
    () =>
      faultAgentSelection(service, {
        ZOOGLASS_HA_FAULT_AGENT_DIRECTORY: "relative-agent",
      }),
    /must be absolute/,
  );
  const selected = faultAgentSelection(service, {
    ZOOGLASS_RELEASE_JAR: service.path,
    ZOOGLASS_RELEASE_JAR_SHA256: service.sha256,
    ZOOGLASS_HA_FAULT_AGENT_DIRECTORY: "/candidate/agent",
  });
  assert.deepEqual(selected, {
    path: "/candidate/agent/ha-fault-agent.jar",
    arguments: [
      "--service-jar",
      service.path,
      "--service-sha256",
      service.sha256,
      "--output",
      "/candidate/agent",
    ],
    explicit: true,
  });
});
