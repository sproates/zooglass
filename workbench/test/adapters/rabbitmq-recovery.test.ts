import assert from "node:assert/strict";
import test from "node:test";
import { rabbitFixture, until } from "./rabbitmq-support.js";

test(
  "RabbitMQ recovers a committed lost receipt before consuming the next ready input",
  { timeout: 180000 },
  async (t) => {
    const app = await rabbitFixture(t);
    await app.publish("A", 1);
    await app.publish("B", 1);
    app.dropReceipts(true);
    const doomed = app.launch();
    await until(
      async () => app.receipts.length > 0,
      "No real committed receipt observed",
    );
    const first = JSON.parse(app.receipts[0]);
    assert.equal(first.status, "committed");
    assert.equal(first.reason, "sqlite");
    doomed.child.kill("SIGKILL");
    assert.deepEqual(await doomed.done, [null, "SIGKILL"]);
    assert.equal((await app.rows())[0].state, "pending");
    const beforeReplay = app.publications.length;
    await app.restart();
    const receiptCount = app.receipts.length;
    const recovering = app.launch();
    await until(
      async () => app.receipts.length > receiptCount,
      "No replay receipt",
    );
    assert.equal(JSON.parse(app.receipts.at(-1)!).reason, "alreadyCommitted");
    assert.equal(
      await app.consumers(),
      0,
      "Subscribed before pending recovery resolved",
    );
    assert.equal(
      await app.count(),
      2,
      "Consumed input while pending replay was unresolved",
    );
    app.dropReceipts(false);
    assert.deepEqual(await recovering.done, [0, null], recovering.error());
    const recovered = await app.rows();
    assert.equal(recovered.length, 1);
    assert.equal(recovered[0].entity, "A");
    assert.equal(recovered[0].state, "resolved");
    const receipt = JSON.parse(recovered[0].receipt!);
    assert.equal(receipt.status, "duplicate");
    assert.equal(receipt.reason, "alreadyCommitted");
    assert.deepEqual(receipt.stream, {
      sourceId: "orders",
      epoch: "first",
      sourceEntityId: "A",
    });
    assert.equal(receipt.publicationSequence, 1);
    assert.equal(receipt.targets.length, 1);
    assert.equal(receipt.targets[0].viewId, "orders");
    assert.equal(receipt.targets[0].entityId, "A");
    assert.equal(receipt.targets[0].status, "accepted");
    assert.equal(receipt.targets[0].fields.length, 1);
    assert.equal(receipt.targets[0].fields[0].field, "state");
    assert.equal(receipt.targets[0].fields[0].status, "accepted");
    const replayed = app.publications.slice(beforeReplay);
    assert.ok(replayed.length > 0, "No post-restart publication observed");
    for (const bytes of replayed) {
      assert.equal(bytes, app.publications[0]);
      assert.equal(bytes, recovered[0].publication);
    }
    assert.equal(await app.count(), 1);
    await app.run();
    assert.deepEqual(
      (await app.rows()).map((r) => [r.entity, r.state]),
      [
        ["A", "resolved"],
        ["B", "resolved"],
      ],
    );
    assert.equal(await app.count(), 0);
  },
);

test(
  "RabbitMQ redelivery after resolved-before-ack death reuses saved evidence",
  { timeout: 120000 },
  async (t) => {
    const app = await rabbitFixture(t);
    await app.publish("A", 1);
    app.blockResolved(true);
    const doomed = app.launch();
    await until(
      async () => app.resolvedBlocked(),
      "No post-resolution admission gate observed",
    );
    assert.equal(
      doomed.child.kill("SIGSTOP"),
      true,
      "Could not freeze observed crash boundary",
    );
    assert.equal((await app.rows())[0].state, "resolved");
    doomed.child.kill("SIGKILL");
    assert.deepEqual(await doomed.done, [null, "SIGKILL"]);
    app.blockResolved(false);
    await until(
      async () => (await app.count()) === 1,
      "Resolved A did not reappear unacknowledged",
    );
    const sent = app.publications.length;
    assert.match((await app.run()).stdout, /Resolved 1 delivery episodes/);
    assert.equal(app.publications.length, sent);
    assert.equal(await app.count(), 0);
  },
);

test(
  "RabbitMQ death before intent leaves input available without inventing evidence",
  { timeout: 120000 },
  async (t) => {
    const app = await rabbitFixture(t);
    await app.publish("A", 1);
    app.blockBeforeIntent(true);
    const doomed = app.launch();
    await until(
      async () => app.resolvedBlocked(),
      "No pre-admission delivery gate",
    );
    assert.equal(
      doomed.child.kill("SIGSTOP"),
      true,
      "Could not freeze observed crash boundary",
    );
    assert.deepEqual(await app.rows(), []);
    assert.equal(await app.count(), 0);
    doomed.child.kill("SIGKILL");
    assert.deepEqual(await doomed.done, [null, "SIGKILL"]);
    app.blockBeforeIntent(false);
    await until(
      async () => (await app.count()) === 1,
      "Unacknowledged input did not return",
    );
    await app.run();
    assert.equal((await app.rows())[0].state, "resolved");
    assert.equal(await app.count(), 0);
  },
);

test(
  "RabbitMQ held delivery needs explicit retry and conflicting retained bytes remain unacked",
  { timeout: 150000 },
  async (t) => {
    const app = await rabbitFixture(t);
    await app.publish("A", 1);
    app.dropReceipts(true);
    await assert.rejects(app.run());
    assert.equal((await app.rows())[0].state, "held");
    const sent = app.publications.length;
    await assert.rejects(app.run());
    assert.equal(app.publications.length, sent);
    app.dropReceipts(false);
    await app.run("retry");
    assert.equal(
      JSON.parse((await app.rows())[0].receipt!).reason,
      "alreadyCommitted",
    );
    assert.equal(await app.count(), 0);
    await app.publish("A", 1, { trailingSpace: true });
    const before = app.publications.length,
      beforeRows = await app.rows();
    await assert.rejects(app.run());
    assert.equal(app.publications.length, before);
    assert.equal(await app.count(), 1);
    assert.deepEqual(await app.rows(), beforeRows);
    assert.match(await app.status(), /stop=conflicting-identity$/);
    await assert.rejects(app.run());
    assert.equal(app.publications.length, before);
  },
);

test(
  "A successful ack before process death does not require that message on restart",
  { timeout: 120000 },
  async (t) => {
    const app = await rabbitFixture(t);
    await app.publish("A", 1);
    await app.publish("B", 2);
    assert.equal(await app.count(), 2);
    app.blockBeforeIntent(true, 2);
    const doomed = app.launch(2);
    await until(
      async () => app.resolvedBlocked(),
      "Second delivery did not reach the pre-intent gate",
    );
    assert.equal(
      doomed.child.kill("SIGSTOP"),
      true,
      "Could not freeze observed crash boundary",
    );
    // Under prefetch one, B can only leave the ready queue once RabbitMQ accepted A's ack.
    assert.equal(await app.count(), 0);
    assert.deepEqual(
      (await app.rows()).map((r) => [r.entity, r.state]),
      [["A", "resolved"]],
    );
    doomed.child.kill("SIGKILL");
    assert.deepEqual(await doomed.done, [null, "SIGKILL"]);
    app.blockBeforeIntent(false);
    await until(
      async () => (await app.count()) === 1,
      "Only the second delivery should return",
    );
    const sent = app.publications.length;
    assert.match((await app.run()).stdout, /Resolved 1 delivery episodes/);
    assert.deepEqual(
      app.publications.slice(sent).map((p) => JSON.parse(p).sourceEntityId),
      ["B"],
    );
    assert.deepEqual(
      (await app.rows()).map((r) => [r.entity, r.revision, r.state]),
      [
        ["A", 1, "resolved"],
        ["B", 2, "resolved"],
      ],
    );
    assert.equal(await app.count(), 0);
  },
);

test(
  "A committed receipt missing the required field leaves the original message held and unacked",
  { timeout: 120000 },
  async (t) => {
    const app = await rabbitFixture(t, "absent");
    await app.publish("A", 1);
    await assert.rejects(app.run());
    const stored = await app.rows();
    assert.equal(stored.length, 1);
    assert.equal(stored[0].entity, "A");
    assert.equal(stored[0].state, "held");
    assert.equal(stored[0].reason, "required-evidence");
    const receipt = JSON.parse(stored[0].receipt!);
    assert.equal(receipt.status, "committed");
    assert.equal(receipt.reason, "sqlite");
    assert.equal(receipt.stream.sourceEntityId, "A");
    assert.equal(receipt.publicationSequence, 1);
    assert.deepEqual(
      receipt.targets.map(
        (target: {
          viewId: string;
          entityId: string;
          fields: { field: string }[];
        }) => [
          target.viewId,
          target.entityId,
          target.fields.map((f) => f.field),
        ],
      ),
      [["orders", "A", ["state"]]],
    );
    assert.deepEqual(app.publications, [stored[0].publication]);
    assert.equal(await app.count(), 1);
    await assert.rejects(app.run());
    assert.deepEqual(app.publications, [stored[0].publication]);
    assert.deepEqual(await app.rows(), stored);
    assert.equal(await app.count(), 1);
  },
);

test(
  "A resolved duplicate with forbidden priority remains unacked and stops intake",
  { timeout: 120000 },
  async (t) => {
    const app = await rabbitFixture(t);
    await app.publish("A", 1);
    await app.run();
    const stored = await app.rows();
    assert.equal(stored.length, 1);
    assert.equal(stored[0].state, "resolved");
    assert.equal(await app.count(), 0);
    await app.publish("A", 1, { priority: true });
    await assert.rejects(app.run());
    assert.match(await app.status(), /unresolved=none stop=INVALID_DELIVERY$/);
    assert.deepEqual(await app.rows(), stored);
    assert.deepEqual(app.publications, [stored[0].publication]);
    assert.equal(await app.count(), 1);
  },
);

test(
  "A memory-only receipt cannot authorise RabbitMQ acknowledgement",
  { timeout: 120000 },
  async (t) => {
    const app = await rabbitFixture(t, "state", "memory");
    await app.publish("A", 1);
    await assert.rejects(app.run());
    const stored = await app.rows();
    assert.equal(stored.length, 1);
    assert.equal(stored[0].state, "held");
    assert.equal(stored[0].reason, "required-evidence");
    const receipt = JSON.parse(stored[0].receipt!);
    assert.equal(receipt.status, "applied");
    assert.equal(receipt.reason, "memory");
    assert.deepEqual(receipt.stream, {
      sourceId: "orders",
      epoch: "first",
      sourceEntityId: "A",
    });
    assert.equal(receipt.publicationSequence, 1);
    assert.equal(receipt.targets.length, 1);
    assert.equal(receipt.targets[0].viewId, "orders");
    assert.equal(receipt.targets[0].entityId, "A");
    assert.equal(receipt.targets[0].status, "accepted");
    assert.equal(receipt.targets[0].fields.length, 1);
    assert.equal(receipt.targets[0].fields[0].field, "state");
    assert.equal(receipt.targets[0].fields[0].status, "accepted");
    assert.equal(await app.count(), 1);
    const count = app.publications.length;
    await assert.rejects(app.run());
    assert.equal(app.publications.length, count);
    assert.deepEqual(await app.rows(), stored);
  },
);
