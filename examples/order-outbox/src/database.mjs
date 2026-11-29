import Database from "better-sqlite3";
import { randomUUID } from "node:crypto";
import {
  openSync,
  closeSync,
  readSync,
  fstatSync,
  lstatSync,
  realpathSync,
  unlinkSync,
} from "node:fs";
import { isAbsolute } from "node:path";
import { configuration } from "./config.mjs";
export const applicationId = 0x5a474f42;
// Closing any raw descriptor for this inode can release the process's SQLite
// locks on POSIX. Refuse a second local owner before its header probe opens.
const ownedFiles = new Set();
const schema = `
CREATE TABLE control(id INTEGER PRIMARY KEY CHECK(id=1), config TEXT NOT NULL, paused INTEGER NOT NULL CHECK(paused IN(0,1)), owner_nonce TEXT NOT NULL, retained_bytes INTEGER NOT NULL CHECK(retained_bytes>=0)) STRICT;
CREATE TABLE orders(order_id TEXT PRIMARY KEY, status TEXT NOT NULL) STRICT;
CREATE TABLE commands(command_id TEXT PRIMARY KEY, content TEXT NOT NULL, result TEXT NOT NULL) STRICT;
CREATE TABLE stream_counters(source_id TEXT NOT NULL, epoch TEXT NOT NULL, entity_id TEXT NOT NULL, sequence INTEGER NOT NULL CHECK(sequence BETWEEN 1 AND 9007199254740991), PRIMARY KEY(source_id,epoch,entity_id)) STRICT;
CREATE TABLE outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, command_id TEXT UNIQUE NOT NULL REFERENCES commands(command_id), bytes TEXT NOT NULL, required TEXT NOT NULL, policy_version INTEGER NOT NULL CHECK(policy_version=1), state TEXT NOT NULL CHECK(state IN('pending','held','blocked','delivered')), receipt TEXT, diagnostic TEXT, reserved_bytes INTEGER NOT NULL CHECK(reserved_bytes>0), retries INTEGER NOT NULL DEFAULT 0 CHECK(retries>=0)) STRICT;
`;
function pathName(path) {
  if (typeof path !== "string" || !isAbsolute(path))
    throw new Error("Use an absolute application database path");
  return path;
}
function settings(db) {
  if (
    db.pragma("journal_mode=DELETE", { simple: true }) !== "delete" ||
    db.pragma("locking_mode=EXCLUSIVE", { simple: true }) !== "exclusive"
  )
    throw new Error("Unsupported SQLite ownership mode");
  db.pragma("synchronous=FULL");
  db.pragma("foreign_keys=ON");
  db.pragma("max_page_count=16384");
  if (
    db.pragma("synchronous", { simple: true }) !== 2 ||
    db.pragma("foreign_keys", { simple: true }) !== 1 ||
    db.pragma("max_page_count", { simple: true }) !== 16384
  )
    throw new Error("SQLite settings not applied");
}
/** Explicit init never overwrites an existing file, including ZooGlass storage. */
export function initialise(path, input) {
  const config = configuration(input);
  pathName(path);
  const fd = openSync(path, "wx", 0o600);
  closeSync(fd);
  let db;
  try {
    db = new Database(path, { timeout: 0, fileMustExist: true });
    settings(db);
    db.transaction(() => {
      db.exec(schema);
      db.pragma(`application_id=${applicationId}`);
      db.pragma("user_version=1");
      db.prepare("INSERT INTO control VALUES(1,?,1,?,0)").run(
        JSON.stringify(config),
        randomUUID(),
      );
    }).exclusive();
  } catch (error) {
    db?.close();
    unlinkSync(path);
    throw error;
  }
  db.close();
}
/** Inspect the header before opening writable or changing any SQLite settings. */
function verifyHeader(canonical) {
  const fd = openSync(canonical, "r");
  try {
    const header = Buffer.alloc(100);
    if (
      !fstatSync(fd).isFile() ||
      readSync(fd, header, 0, 100, 0) !== 100 ||
      header.toString("ascii", 0, 16) !== "SQLite format 3\0" ||
      header.readUInt32BE(68) !== applicationId ||
      header.readUInt32BE(60) !== 1
    )
      throw new Error("Not an initialized order-outbox database");
  } finally {
    closeSync(fd);
  }
}
export function openOwned(path, input) {
  const config = configuration(input);
  pathName(path);
  const file = lstatSync(path, { bigint: true });
  if (!file.isFile())
    throw new Error(
      "Application database must be a regular file, not a symlink",
    );
  if (file.nlink !== 1n)
    throw new Error("Application database must have a single link");
  const inode = `${file.dev}:${file.ino}`;
  if (ownedFiles.has(inode))
    throw new Database.SqliteError(
      "Application database already owned in this process",
      "SQLITE_BUSY",
    );
  const canonical = realpathSync(path);
  let db;
  try {
    verifyHeader(canonical);
    db = new Database(canonical, { timeout: 0, fileMustExist: true });
    settings(db);
    db.transaction(() => {
      const control = db.prepare("SELECT * FROM control WHERE id=1").get();
      if (!control || control.config !== JSON.stringify(config))
        throw new Error(
          "Stored configuration differs; reconcile before opening",
        );
      const updated = db
        .prepare("UPDATE control SET owner_nonce=? WHERE id=1")
        .run(randomUUID());
      if (updated.changes !== 1)
        throw new Error("Application ownership not acquired");
    }).exclusive();
    ownedFiles.add(inode);
    return {
      db,
      config,
      close() {
        if (db.open) {
          db.close();
          ownedFiles.delete(inode);
        }
      },
    };
  } catch (error) {
    db?.close();
    throw error;
  }
}
