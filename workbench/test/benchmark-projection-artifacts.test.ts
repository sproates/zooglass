import assert from "node:assert/strict";
import test from "node:test";
import { mkdtemp, writeFile, rm, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { crc32 } from "node:zlib";
import {
  artifacts,
  readyArtifacts,
  hash,
  type PreparedArtifacts,
} from "../src/benchmark/projection-cost/artifact.js";

// Minimal stored ZIPs: packaging controls, never executable Java or a campaign.
function jar(entries: Record<string, string>) {
  const files: Buffer[] = [],
    directory: Buffer[] = [];
  let offset = 0;
  for (const [name, value] of Object.entries(entries)) {
    const filename = Buffer.from(name),
      bytes = Buffer.from(value),
      crc = crc32(bytes);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50);
    local.writeUInt16LE(20, 4);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(bytes.length, 18);
    local.writeUInt32LE(bytes.length, 22);
    local.writeUInt16LE(filename.length, 26);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(bytes.length, 20);
    central.writeUInt32LE(bytes.length, 24);
    central.writeUInt16LE(filename.length, 28);
    central.writeUInt32LE(offset, 42);
    files.push(local, filename, bytes);
    directory.push(central, filename);
    offset += local.length + filename.length + bytes.length;
  }
  const central = Buffer.concat(directory),
    end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50);
  end.writeUInt16LE(Object.keys(entries).length, 8);
  end.writeUInt16LE(Object.keys(entries).length, 10);
  end.writeUInt32LE(central.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...files, central, end]);
}
test(
  "prepared artifacts pin runtime provenance, reject class collisions and require matching correctness evidence",
  { skip: process.platform === "win32" },
  async () => {
    const root = await mkdtemp(join(tmpdir(), "projection-artifact-test-"));
    try {
      async function file(name: string, bytes: Buffer | string) {
        const path = join(root, name);
        await writeFile(path, bytes);
        return { path, sha256: hash(bytes) };
      }
      const java = await file(
        "java",
        `#!${process.execPath}\nprocess.stderr.write('fixture-java\\n');\n`,
      );
      const { chmod } = await import("node:fs/promises");
      await chmod(java.path, 0o755);
      const runtime = (version: string) =>
        jar({
          "io/zooglass/runtime/ViewCoordinator.class": version,
          "io/zooglass/delivery/SnapshotBroadcaster.class": "class",
        });
      const prepared: PreparedArtifacts = {
        format: "projection-cost-artifacts/v1",
        sourceCommit: "c".repeat(40),
        java: { ...java, version: "fixture-java\n" },
        harness: await file(
          "harness.jar",
          jar({
            "META-INF/MANIFEST.MF":
              "Manifest-Version: 1.0\nMain-Class: io.zooglass.delivery.ProjectionProofHost\nProjection-Proof-Protocol: v1\n\n",
            "io/zooglass/delivery/ProjectionProofHost.class": "host",
          }),
        ),
        dependencies: [
          await file(
            "dependency.jar",
            jar({ "example/Dependency.class": "dep" }),
          ),
        ],
        runtimes: {
          original: {
            ...(await file("original.jar", runtime("original"))),
            commit: "a9a1a9c0160857b4cb47ae156bc8969a019f6ea2",
            tree: "9543ab05a7e9bd637734a2a4dadb491050b9272e",
          },
          projected: {
            ...(await file("projected.jar", runtime("projected"))),
            commit: "f3f106ad53d2b225496e7235dc05d623c5fd5270",
            tree: "7e1139595ea5fbc59b79cfcdab325f1688017320",
          },
        },
      };
      const manifest = join(root, "prepared.json");
      const save = async (value: unknown) =>
        writeFile(manifest, JSON.stringify(value));
      await save(prepared);
      assert.deepEqual(await artifacts(manifest), prepared);
      for (const mutate of [
        (value: PreparedArtifacts) =>
          (value.runtimes.projected.tree = "a".repeat(40)),
        (value: PreparedArtifacts) =>
          (value.runtimes.original.commit = "b".repeat(40)),
        (value: PreparedArtifacts) =>
          (value.runtimes.projected.sha256 = value.runtimes.original.sha256),
        (value: PreparedArtifacts) =>
          (value.dependencies[0].sha256 = "0".repeat(64)),
      ]) {
        const changed = structuredClone(prepared);
        mutate(changed);
        await save(changed);
        await assert.rejects(artifacts(manifest));
      }
      const duplicate = structuredClone(prepared);
      duplicate.dependencies = [
        await file(
          "collision.jar",
          jar({ "io/zooglass/runtime/ViewCoordinator.class": "bad" }),
        ),
      ];
      await save(duplicate);
      await assert.rejects(artifacts(manifest), /embeds runtime/);
      await save(prepared);
      const proof = async (arm: "original" | "projected") =>
        file(
          `verify-${arm}.json`,
          JSON.stringify({
            format: "projection-cost-verification/v1",
            arm,
            exitCode: 0,
            stdout:
              "balanced-history verified: 512 receipts, 512 frames, 16 terminal snapshots\nhot-history verified: 512 receipts, 512 frames, 1 terminal snapshots\nbalanced-latest verified: 512 receipts, 512 frames, 16 terminal snapshots\n",
            harnessSha256: prepared.harness.sha256,
            runtimeSha256: prepared.runtimes[arm].sha256,
            dependencies: prepared.dependencies.map((dep) => dep.sha256),
          }),
        );
      const ready = {
        prepared: manifest,
        preparedSha256: hash(await readFile(manifest)),
        verification: {
          original: await proof("original"),
          projected: await proof("projected"),
        },
      };
      const readyPath = join(root, "ready.json");
      await writeFile(readyPath, JSON.stringify(ready));
      assert.deepEqual(await readyArtifacts(readyPath), prepared);
      const wrongCount = JSON.parse(
        await readFile(ready.verification.projected.path, "utf8"),
      );
      wrongCount.stdout = wrongCount.stdout.replaceAll("512", "16");
      const changedProof = JSON.stringify(wrongCount);
      await writeFile(ready.verification.projected.path, changedProof);
      ready.verification.projected.sha256 = hash(changedProof);
      await writeFile(readyPath, JSON.stringify(ready));
      await assert.rejects(readyArtifacts(readyPath), /full-size shapes/);
      await writeFile(ready.verification.projected.path, "{}");
      await assert.rejects(
        readyArtifacts(readyPath),
        /Correctness proof changed/,
      );
    } finally {
      await rm(root, { recursive: true, force: true });
    }
  },
);
