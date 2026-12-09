import assert from "node:assert/strict";
import test from "node:test";
import {
  mkdtempSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  writeFileSync,
  rmSync,
  symlinkSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { spawnSync } from "node:child_process";
import { releaseRecordErrors } from "./release-records.mjs";

const path = "zooglass/embedded/releases/1.2.3.json";
function fixture() {
  const names = [
    "bundle.zip",
    "manifest.json",
    "candidate.json",
    "compatibility.json",
    "compatibility-baseline.tar.gz",
    "reproducibility.json",
    "public-key.asc",
    "release-notes.md",
    "public-consumer-report.json",
    "public-preparation-manifest.json",
    "public-preparation-reference.json",
  ];
  return {
    format: 1,
    coordinates: "io.zooglass:zooglass-embedded:1.2.3",
    sourceCommit: "a".repeat(40),
    publicationDate: "2026-12-09",
    deploymentId: "01234567-89ab-4cde-8fab-0123456789ab",
    primaryFingerprint: "B".repeat(40),
    assets: Object.fromEntries(
      names.map((name) => [
        name,
        {
          sha256: "c".repeat(64),
          url: `https://github.com/sproates/zooglass/releases/download/embedded-v1.2.3/${name}`,
        },
      ]),
    ),
  };
}

test("published indexes and a new independent version are valid", () => {
  assert.deepEqual(releaseRecordErrors(path, fixture()), []);
  const dir = new URL("../../zooglass/embedded/releases/", import.meta.url);
  for (const name of readdirSync(dir)) {
    if (!name.endsWith(".json")) continue;
    assert.deepEqual(
      releaseRecordErrors(
        `zooglass/embedded/releases/${name}`,
        JSON.parse(readFileSync(new URL(name, dir), "utf8")),
      ),
      [],
    );
  }
});

test("invalid identity, schema, dates and evidence links are rejected", () => {
  const cases = [
    [(r) => (r.format = 2), /format/],
    [
      (r) => (r.coordinates = "io.zooglass:zooglass-embedded:1.2.4"),
      /coordinates/,
    ],
    [(r) => (r.sourceCommit = "main"), /source commit/],
    [(r) => (r.publicationDate = "2026-02-30"), /publication date/],
    [(r) => (r.publicationDate = []), /publication date/],
    [(r) => (r.deploymentId = "missing"), /deployment ID/],
    [(r) => (r.primaryFingerprint = "1234"), /fingerprint/],
    [(r) => (r.baselineManifestSha256 = "bad"), /baseline/],
    [(r) => (r.unexpected = true), /index fields/],
    [(r) => delete r.assets["bundle.zip"], /missing asset/],
    [(r) => (r.assets = []), /assets must/],
    [(r) => (r.assets["bundle.zip"] = null), /invalid fields/],
    [(r) => (r.assets["bundle.zip"].sha256 = "bad"), /SHA-256/],
    [(r) => (r.assets["bundle.zip"].url += "?token=anything"), /release URL/],
    [
      (r) => (r.assets["bundle.zip"].url = "https://example.com/bundle.zip"),
      /release URL/,
    ],
    [
      (r) =>
        (r.assets["bundle.zip"].url =
          "https://github.com/sproates/zooglass/releases/download/embedded-v1.2.2/bundle.zip"),
      /release URL/,
    ],
    [(r) => (r.assets["../bundle.zip"] = r.assets["bundle.zip"]), /asset name/],
  ];
  for (const [mutate, expected] of cases) {
    const record = fixture();
    mutate(record);
    assert.match(releaseRecordErrors(path, record).join("\n"), expected);
  }
  for (const record of [null, [], 1])
    assert.ok(releaseRecordErrors(path, record).length);
});

test("the actual documentation CI command rejects malformed records and symlinks", () => {
  const root = mkdtempSync(join(tmpdir(), "release-index-"));
  const file = join(root, path);
  const run = () =>
    spawnSync(
      process.execPath,
      [new URL("./docs.mjs", import.meta.url).pathname],
      { cwd: root, encoding: "utf8" },
    );
  try {
    mkdirSync(join(root, "zooglass/embedded/releases"), { recursive: true });
    writeFileSync(
      join(root, "validation-plan.json"),
      JSON.stringify({ paths: [path] }),
    );
    writeFileSync(file, JSON.stringify(fixture()));
    assert.equal(run().status, 0);
    writeFileSync(file, "{");
    assert.equal(run().status, 1);
    const invalid = fixture();
    invalid.assets["bundle.zip"].sha256 = "bad";
    writeFileSync(file, JSON.stringify(invalid));
    assert.match(run().stderr, /invalid SHA-256/);
    rmSync(file);
    // Deletion is a reviewed record removal; no vanished file is read.
    assert.equal(run().status, 0);
    writeFileSync(join(root, "target.json"), JSON.stringify(fixture()));
    symlinkSync(join(root, "target.json"), file);
    assert.match(run().stderr, /regular index file/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
