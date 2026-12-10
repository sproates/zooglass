import assert from "node:assert/strict";
import test from "node:test";
import { javaServiceEnvironment } from "../src/service/java-environment.js";

test("Java excludes only the fixture selector and preserves parent and real HA settings", () => {
  const parent = Object.freeze({
    ZOOGLASS_HA_FAULT_AGENT_DIRECTORY: "/prepared/agent",
    ZOOGLASS_HA_DATABASE_URL: "jdbc:postgresql://fixture/database",
    ZOOGLASS_HA_RUNTIME_ID: "node-a",
    ZOOGLASS_RELEASE_JAR: "/prepared/service.jar",
    JAVA_HOME: "/prepared/jdk",
    SPRING_APPLICATION_JSON: '{"zooglass.deployment.profile":"ha-static-v1"}',
  });
  const child = javaServiceEnvironment(parent);
  assert.deepEqual(child, {
    ZOOGLASS_HA_DATABASE_URL: parent.ZOOGLASS_HA_DATABASE_URL,
    ZOOGLASS_HA_RUNTIME_ID: parent.ZOOGLASS_HA_RUNTIME_ID,
    ZOOGLASS_RELEASE_JAR: parent.ZOOGLASS_RELEASE_JAR,
    JAVA_HOME: parent.JAVA_HOME,
    SPRING_APPLICATION_JSON: parent.SPRING_APPLICATION_JSON,
  });
  assert.equal(parent.ZOOGLASS_HA_FAULT_AGENT_DIRECTORY, "/prepared/agent");
  assert.deepEqual(javaServiceEnvironment({ PATH: "/bin" }), { PATH: "/bin" });
});
