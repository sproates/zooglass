import test from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { join } from "node:path";
import { fixture, first } from "./support.mjs";
const exec = promisify(execFile);
test("CLI applies, inspects and bounds inputs before acquiring ownership", async (t) => {
  const f = await fixture(t);
  const config = join(f.directory, "config.json");
  const input = join(f.directory, "command.json");
  await writeFile(config, JSON.stringify(f.config));
  await writeFile(input, JSON.stringify(first));
  const cli = fileURLToPath(new URL("../src/cli.mjs", import.meta.url));
  const call = (...args) =>
    exec(process.execPath, [cli, ...args], { timeout: 5000 });
  const applied = await call("apply", f.path, config, input);
  assert.equal(JSON.parse(applied.stdout).publicationSequence, 1);
  const state = JSON.parse((await call("inspect", f.path, config)).stdout);
  assert.equal(state.paused, true);
  assert.equal(state.outbox.length, 1);
  await writeFile(input, " ".repeat(4097));
  await assert.rejects(call("apply", f.path, config, input), /byte limit/);
  await writeFile(input, '{"commandId":');
  await assert.rejects(call("apply", f.path, config, input), /Invalid JSON/);
  await assert.rejects(
    call("resume", f.path, config, "wrong"),
    /Confirm reconciled/,
  );
  await call("resume", f.path, config, "history-1");
  await call("pause", f.path, config);
  assert.equal(
    JSON.parse((await call("inspect", f.path, config)).stdout).paused,
    true,
  );
});
