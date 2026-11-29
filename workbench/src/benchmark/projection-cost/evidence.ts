import { readFile, stat, writeFile } from "node:fs/promises";
import { limits, requireValue } from "./protocol.js";

export async function save(
  path: string,
  value: unknown,
  maximum: number = limits.documentBytes,
) {
  const bytes = Buffer.from(JSON.stringify(value, null, 2) + "\n");
  requireValue(bytes.length <= maximum, "Evidence document exceeds size bound");
  await writeFile(path, bytes, { flag: "wx" });
}
export async function readJson(
  path: string,
  maximum: number = limits.documentBytes,
): Promise<unknown> {
  requireValue(
    (await stat(path)).size <= maximum,
    "Evidence document exceeds size bound",
  );
  const bytes = await readFile(path);
  requireValue(bytes.length <= maximum, "Evidence document exceeds size bound");
  return JSON.parse(bytes.toString("utf8"));
}
