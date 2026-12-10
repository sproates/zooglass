import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { copyFile, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { isAbsolute, join } from "node:path";

/** Copy an explicitly supplied release artifact; never select or build a fallback. */
export async function isolatedReleaseService(
  environment: NodeJS.ProcessEnv = process.env,
) {
  const candidate = environment.ZOOGLASS_RELEASE_JAR;
  const pin = environment.ZOOGLASS_RELEASE_JAR_SHA256;
  assert.ok(
    candidate && isAbsolute(candidate),
    "ZOOGLASS_RELEASE_JAR must name an absolute prepared candidate",
  );
  assert.ok(
    pin && pin.length === 64 && /^[a-f0-9]{64}$/.test(pin),
    "ZOOGLASS_RELEASE_JAR_SHA256 is required",
  );
  const hash = async (path: string) =>
    createHash("sha256")
      .update(await readFile(path))
      .digest("hex");
  assert.equal(
    await hash(candidate),
    pin,
    "Candidate differs from supplied pin",
  );
  const directory = await mkdtemp(join(tmpdir(), "zooglass-release-browser-"));
  const copied = join(directory, "target/zooglass.jar");
  const verify = async () => {
    assert.equal(await hash(candidate), pin, "Original candidate changed");
    assert.equal(await hash(copied), pin, "Executed candidate changed");
  };
  try {
    await mkdir(join(directory, "target"));
    await copyFile(candidate, copied);
    await verify();
  } catch (error) {
    await rm(directory, { recursive: true, force: true });
    throw error;
  }
  return {
    serviceDirectory: directory,
    verify,
    async close() {
      try {
        await verify();
      } finally {
        await rm(directory, { recursive: true, force: true });
      }
    },
  };
}
