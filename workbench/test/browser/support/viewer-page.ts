import { readFile, readdir } from "node:fs/promises";
import { join, resolve } from "node:path";

export async function viewerPage(name: "protected" | "fleet") {
  const files = new Map<string, readonly [string, Buffer]>();
  files.set("/", [
    "text/html",
    await readFile(new URL(`./${name}-viewer.html`, import.meta.url)),
  ]);
  const root = resolve("../clients/browser/dist");
  for (const file of await readdir(root, { recursive: true })) {
    if (file.endsWith(".js")) {
      files.set("/" + file.replaceAll("\\", "/"), [
        "text/javascript",
        await readFile(join(root, file)),
      ]);
    }
  }
  return files;
}
