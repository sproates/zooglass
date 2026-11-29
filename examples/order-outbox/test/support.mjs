import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import Database from "better-sqlite3";
import { initialise } from "../src/database.mjs";
export const config = Object.freeze({
  origin: "http://127.0.0.1:8081",
  sourceId: "orders",
  epoch: "example-1",
  viewId: "orders",
  field: "status",
  continuity: "history-1",
});
export async function fixture(t, patch = {}) {
  const directory = await mkdtemp(join(tmpdir(), "order-outbox-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const path = join(directory, "application.db");
  const settings = { ...config, ...patch };
  initialise(path, settings);
  return { directory, path, config: settings };
}
export function inspectDatabase(path) {
  const db = new Database(path, { readonly: true, fileMustExist: true });
  try {
    return Object.fromEntries(
      ["orders", "commands", "stream_counters", "outbox", "control"].map(
        (table) => [table, db.prepare(`SELECT * FROM ${table}`).all()],
      ),
    );
  } finally {
    db.close();
  }
}
export const first = { commandId: "c1", orderId: "order-1", status: "placed" };
