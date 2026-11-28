import { createHash } from "node:crypto";
import { readFile, stat } from "node:fs/promises";
import { buffer } from "node:stream/consumers";
import { fromBufferPromise } from "yauzl";

export const hash = (bytes: Uint8Array | string) =>
  createHash("sha256").update(bytes).digest("hex");

/** Validate prepared packaging before executing any code. No build or dependency resolution. */
export async function artifacts(proof: string, runtime: string) {
  if (
    (await stat(proof)).size > 128 * 1024 * 1024 ||
    (await stat(runtime)).size > 32 * 1024 * 1024
  )
    throw new Error("Prepared artifact exceeds size bound");
  const proofBytes = await readFile(proof);
  const runtimeBytes = await readFile(runtime);
  const zip = await fromBufferPromise(proofBytes);
  let manifest: string | undefined;
  let embedded: Buffer | undefined;
  let main = false;
  let count = 0;
  const names = new Set<string>();
  try {
    for await (const entry of zip.eachEntry()) {
      if (++count > 8192) throw new Error("Proof JAR entry limit");
      if (names.has(entry.fileName)) throw new Error("Duplicate JAR entry");
      names.add(entry.fileName);
      if (
        entry.fileName ===
        "BOOT-INF/classes/io/zooglass/delivery/OutputProofHost.class"
      )
        main = true;
      if (
        entry.fileName ===
        "BOOT-INF/classes/io/zooglass/runtime/ViewCoordinator.class"
      )
        throw new Error("Proof duplicates production coordinator");
      if (entry.fileName === "META-INF/MANIFEST.MF") {
        if (manifest !== undefined || entry.uncompressedSize > 65536)
          throw new Error("Ambiguous manifest");
        manifest = (await buffer(await zip.openReadStreamPromise(entry)))
          .toString("utf8")
          .replace(/\r?\n /g, "");
      }
      if (
        /^BOOT-INF\/lib\/zooglass-[\w.-]+-runtime\.jar$/.test(entry.fileName)
      ) {
        if (embedded || entry.uncompressedSize > 32 * 1024 * 1024)
          throw new Error("Ambiguous runtime dependency");
        embedded = await buffer(await zip.openReadStreamPromise(entry));
      }
    }
  } finally {
    zip.close();
  }
  const attributes = new Map<string, string>();
  if (manifest) {
    for (const line of manifest.split(/\r?\n/)) {
      if (!line) break;
      const header = /^([A-Za-z0-9_-]+): (.*)$/.exec(line);
      if (!header || attributes.has(header[1].toLowerCase()))
        throw new Error("Ambiguous manifest attributes");
      attributes.set(header[1].toLowerCase(), header[2]);
    }
  }
  if (
    attributes.get("output-proof-protocol") !== "v2" ||
    !main ||
    !embedded ||
    attributes.get("main-class") !==
      "org.springframework.boot.loader.launch.JarLauncher" ||
    attributes.get("start-class") !== "io.zooglass.delivery.OutputProofHost" ||
    attributes.has("class-path") ||
    attributes.has("launcher-agent-class") ||
    hash(embedded) !== hash(runtimeBytes)
  )
    throw new Error(
      "Expected prepared output proof with the matching production runtime",
    );
  return { proofSha256: hash(proofBytes), runtimeSha256: hash(runtimeBytes) };
}
