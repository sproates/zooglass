import assert from "node:assert/strict";
import test from "node:test";
import { waitForRestoredProxy } from "../src/ha-cases/proxy-cases.js";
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
