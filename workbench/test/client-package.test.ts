import assert from "node:assert/strict";
import test from "node:test";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import {
  mkdtemp,
  mkdir,
  cp,
  readFile,
  readdir,
  writeFile,
  appendFile,
  rm,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  Decimal as ClientDecimal,
  parseJson,
} from "@zooglass/node/internal/lossless";
import { Decimal as WorkbenchDecimal } from "../src/json/lossless.js";
import { Decimal as TimelineDecimal } from "../src/timeline/json.js";
import { stageClientPackage } from "../src/ha-fixture/client-package.js";

const exec = promisify(execFile);

test("client, Workbench and timeline share one exact-number constructor", () => {
  assert.equal(ClientDecimal, WorkbenchDecimal);
  assert.equal(ClientDecimal, TimelineDecimal);
  const number = parseJson("9007199254740993");
  assert.ok(number instanceof WorkbenchDecimal);
  assert.ok(number instanceof TimelineDecimal);
  assert.equal(number.text, "9007199254740993");
});

test("isolated sidecar imports the staged package and timeline identity seals its executed parser", async () => {
  const fixture = await mkdtemp(join(tmpdir(), "client-package-"));
  try {
    await stageClientPackage(fixture);
    assert.deepEqual(
      (await readdir(join(fixture, "node_modules/@zooglass/node"))).sort(),
      ["dist", "package.json"],
    );
    assert.deepEqual(
      await readdir(join(fixture, "node_modules/@zooglass/node/dist")),
      ["lossless.js"],
    );
    await writeFile(join(fixture, "package.json"), '{"type":"module"}');
    for (const dir of ["timeline", "scenario", "service", "json"])
      await mkdir(join(fixture, dir));
    // These forwarding/manifest modules contain plain ESM, also used by compiled output.
    for (const [source, target] of [
      ["json/lossless.ts", "json/lossless.js"],
      ["timeline/json.ts", "timeline/json.js"],
      ["timeline/manifest.ts", "timeline/manifest.js"],
    ])
      await cp(
        new URL(`../src/${source}`, import.meta.url),
        join(fixture, target),
      );
    await writeFile(
      join(fixture, "service/runtime-configuration.js"),
      "export {};\n",
    );
    await writeFile(
      join(fixture, "check.mjs"),
      `
      import assert from 'node:assert/strict';
      import { Decimal as A } from '@zooglass/node/internal/lossless';
      import { Decimal as B } from './json/lossless.js';
      import { Decimal as C } from './timeline/json.js';
      import { workbenchIdentity } from './timeline/manifest.js';
      assert.equal(A, B); assert.equal(B, C);
      console.log(await workbenchIdentity());
    `,
    );
    const run = () =>
      exec(process.execPath, [join(fixture, "check.mjs")], {
        cwd: fixture,
        env: { ...process.env, NODE_PATH: "" },
        timeout: 10000,
      });
    const before = (await run()).stdout.trim();
    assert.match(before, /^[a-f0-9]{64}$/);
    await appendFile(
      join(fixture, "json/lossless.js"),
      "\n// changed forwarding module\n",
    );
    const forwarded = (await run()).stdout.trim();
    assert.notEqual(forwarded, before);
    await appendFile(
      join(fixture, "node_modules/@zooglass/node/dist/lossless.js"),
      "\n// changed executed dependency\n",
    );
    assert.notEqual((await run()).stdout.trim(), forwarded);
    const manifest = JSON.parse(
      await readFile(
        join(fixture, "node_modules/@zooglass/node/package.json"),
        "utf8",
      ),
    );
    assert.equal(manifest.name, "@zooglass/node");
  } finally {
    await rm(fixture, { recursive: true, force: true });
  }
});
