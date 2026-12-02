import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import test from "node:test";
import { checkPrepared, classpath } from "./support/java-publication-probe.js";

test(
  "Java publication wire contracts reject ambiguous evidence",
  { timeout: 15000 },
  async () => {
    await checkPrepared();
    for (const contract of ["WireContractTest", "LifecycleContractTest"]) {
      const { stdout } = await promisify(execFile)(
        "java",
        ["-cp", classpath, `io.zooglass.client.${contract}`],
        { timeout: 10000 },
      );
      assert.match(stdout, /passed/i);
    }
  },
);
