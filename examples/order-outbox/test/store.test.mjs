import assert from "node:assert/strict";
import test from "node:test";
import { fork } from "node:child_process";
import { once } from "node:events";
import { join } from "node:path";
import { link, readFile, unlink, writeFile } from "node:fs/promises";
import Database from "better-sqlite3";
import { OrderStore } from "../src/store.mjs";
import { initialise } from "../src/database.mjs";
import { fixture, first, inspectDatabase } from "./support.mjs";

test("business state, stream identity, command result and outbox commit together", async (t) => {
  const f = await fixture(t);
  const store = new OrderStore(f.path, f.config);
  const original = store.apply(first);
  assert.equal(original.publicationSequence, 1);
  assert.equal(
    store.apply({ ...first, commandId: "c2", status: "paid" })
      .publicationSequence,
    2,
  );
  assert.deepEqual(store.apply(first), original);
  assert.throws(
    () => store.apply({ ...first, status: "shipped" }),
    /identity conflict/,
  );
  store.close();
  const saved = inspectDatabase(f.path);
  assert.equal(saved.orders[0].status, "paid");
  assert.equal(saved.commands.length, 2);
  assert.equal(saved.stream_counters[0].sequence, 2);
  assert.equal(saved.outbox.length, 2);
  assert.deepEqual(JSON.parse(saved.outbox[0].bytes), {
    sourceId: "orders",
    epoch: "example-1",
    sourceEntityId: "order-1",
    publicationSequence: 1,
    type: "order-status",
    payload: { orderId: "order-1", status: "placed" },
  });
  assert.deepEqual(JSON.parse(saved.commands[0].result), original);
  const reopened = new OrderStore(f.path, f.config);
  assert.deepEqual(reopened.apply(first), original);
  reopened.close();
});
test("SQLite abort after business updates rolls back every application record and sequence", async (t) => {
  const f = await fixture(t);
  let db = new Database(f.path);
  db.exec(
    "CREATE TRIGGER fail_outbox BEFORE INSERT ON outbox BEGIN SELECT RAISE(ABORT,'injected outbox failure'); END;",
  );
  db.close();
  const store = new OrderStore(f.path, f.config);
  assert.throws(() => store.apply(first), /injected outbox/);
  store.close();
  const saved = inspectDatabase(f.path);
  for (const table of ["orders", "commands", "stream_counters", "outbox"])
    assert.equal(saved[table].length, 0);
  assert.equal(saved.control[0].retained_bytes, 0);
  db = new Database(f.path);
  db.exec("DROP TRIGGER fail_outbox");
  db.close();
  const recovered = new OrderStore(f.path, f.config);
  assert.equal(recovered.apply(first).publicationSequence, 1);
  recovered.close();
});
for (const patch of [
  { maxCommands: 1 },
  { maxOrders: 1 },
  { maxRetainedBytes: 1 },
])
  test(`finite capacity ${JSON.stringify(patch)} rejects without partial changes`, async (t) => {
    const f = await fixture(t, patch);
    const store = new OrderStore(f.path, f.config);
    if (patch.maxRetainedBytes) {
      assert.throws(() => store.apply(first), /capacity/);
      assert.equal(store.inspect().outbox.length, 0);
    } else {
      const original = store.apply(first);
      assert.throws(
        () => store.apply({ ...first, commandId: "c2", orderId: "order-2" }),
        /capacity/,
      );
      assert.deepEqual(store.apply(first), original);
      assert.equal(store.inspect().outbox.length, 1);
    }
    store.close();
  });
test("business row recreation retains stream sequence and command evidence", async (t) => {
  const f = await fixture(t, { maxOrders: 1 });
  let store = new OrderStore(f.path, f.config);
  const original = store.apply(first);
  store.close();
  const db = new Database(f.path);
  db.exec("DELETE FROM orders");
  db.close();
  store = new OrderStore(f.path, f.config);
  assert.throws(
    () => store.apply({ ...first, commandId: "new", orderId: "order-2" }),
    /capacity/,
  );
  assert.equal(
    store.apply({ ...first, commandId: "c2", status: "paid" })
      .publicationSequence,
    2,
  );
  assert.deepEqual(store.apply(first), original);
  store.close();
});
test("ordinary opens reject missing, foreign and mismatched stores without modifying them", async (t) => {
  const f = await fixture(t);
  assert.throws(() => initialise(f.path, f.config), /EEXIST/);
  const missing = join(f.directory, "missing.db");
  assert.throws(() => new OrderStore(missing, f.config), /ENOENT/);
  const foreign = join(f.directory, "foreign.db");
  const db = new Database(foreign);
  db.exec("CREATE TABLE foreign_data(value TEXT)");
  db.close();
  const before = await readFile(foreign);
  assert.throws(() => new OrderStore(foreign, f.config), /Not an initialized/);
  assert.deepEqual(await readFile(foreign), before);
  assert.throws(
    () => new OrderStore(f.path, { ...f.config, epoch: "different" }),
    /configuration differs/,
  );
  const store = new OrderStore(f.path, f.config);
  assert.equal(store.inspect().paused, true);
  assert.throws(() => store.resume("wrong-history"), /Confirm/);
  store.close();
  await writeFile(join(f.directory, "note.txt"), "not sqlite");
  assert.throws(
    () => new OrderStore(join(f.directory, "note.txt"), f.config),
    /Not an initialized/,
  );
});
for (const mode of ["idle", "transaction"])
  test(`live ownership ${mode} excludes a second process and recovers after SIGKILL`, async (t) => {
    const f = await fixture(t);
    const initial = new OrderStore(f.path, f.config);
    initial.apply(first);
    initial.close();
    const child = fork(
      new URL("./owner-child.mjs", import.meta.url),
      [f.path, JSON.stringify(f.config), mode],
      { stdio: ["ignore", "ignore", "inherit", "ipc"] },
    );
    t.after(() => child.kill("SIGKILL"));
    const [ready] = await once(child, "message", {
      signal: AbortSignal.timeout(5000),
    });
    assert.equal(ready.kind, "ready");
    const probe = once(child, "message");
    child.send("probe");
    assert.equal((await probe)[0].kind, "probe");
    assert.throws(
      () => new OrderStore(f.path, f.config),
      (e) => e.code === "SQLITE_BUSY",
    );
    const exited = once(child, "exit");
    child.kill("SIGKILL");
    await exited;
    const recovered = new OrderStore(f.path, f.config);
    assert.equal(recovered.inspect().orders[0].status, "placed");
    assert.equal(
      recovered.apply({ ...first, commandId: "c2", status: "paid" })
        .publicationSequence,
      2,
    );
    recovered.close();
  });

test("refused local reopen preserves exclusive ownership against another process", async (t) => {
  const f = await fixture(t);
  const owner = new OrderStore(f.path, f.config);
  try {
    assert.throws(
      () => new OrderStore(f.path, f.config),
      (e) => e.code === "SQLITE_BUSY",
    );
    const child = fork(
      new URL("./owner-child.mjs", import.meta.url),
      [f.path, JSON.stringify(f.config), "idle"],
      { stdio: ["ignore", "ignore", "inherit", "ipc"] },
    );
    const exited = once(child, "exit");
    try {
      const [result] = await once(child, "message", {
        signal: AbortSignal.timeout(5000),
      });
      assert.deepEqual(result, { kind: "refused", code: "SQLITE_BUSY" });
    } finally {
      child.kill("SIGKILL");
      await exited;
    }
    assert.equal(owner.apply(first).publicationSequence, 1);
  } finally {
    owner.close();
  }
  const next = new OrderStore(f.path, f.config);
  next.close();
});

test("hard-linked stores are refused before opening either alias", async (t) => {
  const f = await fixture(t);
  const alias = join(f.directory, "alias.db");
  await link(f.path, alias);
  for (const path of [alias, f.path])
    assert.throws(() => new OrderStore(path, f.config), /single link/);
  await unlink(alias);
  const store = new OrderStore(f.path, f.config);
  store.close();
});

test("reservation includes every stored application string and future delivery evidence", async (t) => {
  const f = await fixture(t, {
    sourceId: "s".repeat(128),
    epoch: "e".repeat(128),
    maxReceiptBytes: 65536,
  });
  const store = new OrderStore(f.path, f.config);
  store.apply({
    ...first,
    commandId: "c".repeat(128),
    orderId: "o".repeat(128),
  });
  store.close();
  const saved = inspectDatabase(f.path);
  const storedStrings = [
    saved.orders[0],
    saved.commands[0],
    saved.stream_counters[0],
    saved.outbox[0],
  ]
    .flatMap(Object.values)
    .filter((value) => typeof value === "string")
    .reduce((sum, value) => sum + Buffer.byteLength(value), 0);
  assert.ok(
    saved.control[0].retained_bytes >=
      storedStrings + f.config.maxReceiptBytes + 4096,
  );
});
