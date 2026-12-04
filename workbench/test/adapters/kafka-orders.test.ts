import assert from "node:assert/strict";
import { setTimeout as delay } from "node:timers/promises";
import test from "node:test";
import { orderExample, type ExampleEntry } from "./kafka-orders-support.js";

const sources: Record<string, string> = {
  order: "orders",
  payment: "payments",
  delivery: "deliveries",
};

function receipt(
  entry: ExampleEntry,
  status: "committed" | "duplicate",
  field: string,
  entity: string,
  sequence: number,
) {
  assert.equal(entry.state, "resolved");
  assert.ok(entry.receipt);
  const value = JSON.parse(entry.receipt);
  assert.equal(value.status, status);
  assert.equal(
    value.reason,
    status === "committed" ? "sqlite" : "alreadyCommitted",
  );
  const publication = JSON.parse(entry.publication);
  assert.equal(publication.publicationSequence, sequence);
  assert.equal(publication.sourceEntityId, entity);
  assert.deepEqual(value.stream, {
    sourceId: sources[field],
    epoch: "example-1",
    sourceEntityId: entity,
  });
  assert.equal(value.publicationSequence, sequence);
  const target = value.targets.find(
    (item: { viewId: string; entityId: string }) =>
      item.viewId === "orders" && item.entityId === entity,
  );
  assert.ok(target);
  assert.equal(target.status, "accepted");
  assert.equal(
    target.fields.find((item: { field: string }) => item.field === field)
      ?.status,
    "accepted",
  );
}

test(
  "three Kafka sources compose orders and recover a lost receipt across restart",
  { timeout: 240000 },
  async (t) => {
    const app = await orderExample(t);
    assert.equal(app.inputs.length, 9);
    await app.run("init");
    assert.deepEqual(await app.checkpoints(), {
      orders: 0,
      payments: 0,
      deliveries: 0,
    });
    // Separately authored expectations: no oracle is derived from adapter output or the input file.
    const steps = [
      {
        offset: 0,
        positions: { orders: 1, payments: 0, deliveries: 0 },
        field: "order",
        entity: "A",
        sequence: 1,
      },
      {
        offset: 1,
        positions: { orders: 2, payments: 0, deliveries: 0 },
        field: "order",
        entity: "B",
        sequence: 2,
      },
      {
        offset: 0,
        positions: { orders: 2, payments: 1, deliveries: 0 },
        field: "payment",
        entity: "A",
        sequence: 1,
      },
      {
        offset: 0,
        positions: { orders: 2, payments: 1, deliveries: 1 },
        field: "delivery",
        entity: "A",
        sequence: 1,
      },
      {
        offset: 2,
        positions: { orders: 3, payments: 1, deliveries: 1 },
        field: "order",
        entity: "A",
        sequence: 3,
      },
    ];
    for (const [index, expected] of steps.entries()) {
      assert.equal(await app.emit(index), expected.offset);
      await app.run();
      assert.deepEqual(await app.checkpoints(), expected.positions);
      const stored = await app.entries();
      assert.equal(stored.length, index + 1);
      receipt(
        stored.find(
          (row) =>
            row.topic === app.inputs[index].topic &&
            row.record_offset === expected.offset,
        )!,
        "committed",
        expected.field,
        expected.entity,
        expected.sequence,
      );
      if (index === 0) {
        const partial = await app.snapshot("A");
        assert.deepEqual(partial.data, { order: { status: "placed" } });
        assert.equal(partial.status.publication, "partial");
        assert.deepEqual(partial.status.missingFields, ["delivery", "payment"]);
        assert.equal(partial.status.fields.delivery.freshness, "absent");
      }
    }
    const complete = {
      order: { status: "placed" },
      payment: { status: "paid" },
      delivery: { status: "packed" },
    };
    assert.deepEqual((await app.snapshot("A")).data, complete);
    assert.deepEqual((await app.snapshot("A")).publicationSequences, {
      order: [3],
      payment: [1],
      delivery: [1],
    });
    assert.equal((await app.snapshot("A")).status.publication, "ready");
    assert.deepEqual((await app.snapshot("B")).data, {
      order: { status: "placed" },
    });
    assert.deepEqual((await app.snapshot("B")).status.missingFields, [
      "delivery",
      "payment",
    ]);
    const original = JSON.parse(app.relay.sent[0]),
      repeated = JSON.parse(app.relay.sent[4]);
    assert.deepEqual(repeated.payload, original.payload);
    assert.equal(original.publicationSequence, 1);
    assert.equal(repeated.publicationSequence, 3); // Same business payload at a new log position is new input.

    const staleDeadline = Date.now() + 25000;
    while (
      (await app.snapshot("A")).status.fields.delivery.freshness !== "stale"
    ) {
      assert.ok(
        Date.now() < staleDeadline,
        "Delivery contribution did not become stale",
      );
      await delay(100);
    }
    assert.deepEqual((await app.snapshot("A")).data, complete); // Staleness is visible metadata, not deletion.
    const observed = app.relay.holdNext();
    assert.equal(await app.emit(5), 1);
    const adapter = app.spawnAdapter();
    const committed = await Promise.race([
      observed,
      adapter.closed.then(() => {
        throw new Error(
          "Adapter exited before observed receipt: " + adapter.diagnostics(),
        );
      }),
    ]);
    assert.equal(JSON.parse(committed).status, "committed");
    adapter.child.kill("SIGKILL");
    const [, signal] = await adapter.closed;
    assert.equal(signal, "SIGKILL");
    const pending = (await app.entries()).find(
      (row) => row.topic === "deliveries" && row.record_offset === 1,
    )!;
    assert.equal(pending.state, "pending");
    assert.equal(pending.receipt, null);
    assert.equal(pending.publication, app.relay.sent[5]);
    assert.deepEqual(await app.checkpoints(), {
      orders: 3,
      payments: 1,
      deliveries: 1,
    });
    const updated = { ...complete, delivery: { status: "in_transit" } };
    const beforeRestart = await app.snapshot("A");
    assert.deepEqual(beforeRestart.data, updated);
    const deliveryReceivedAt =
      beforeRestart.status.fields.delivery.receivedAtMillis;
    assert.ok(Number.isInteger(deliveryReceivedAt));
    await app.stop();
    await app.start();
    assert.deepEqual((await app.snapshot("A")).data, updated);
    app.relay.release();
    await app.run();
    assert.equal(app.relay.sent.length, 7);
    assert.equal(app.relay.sent[6], pending.publication);
    const recovered = (await app.entries()).find(
      (row) => row.topic === "deliveries" && row.record_offset === 1,
    )!;
    receipt(recovered, "duplicate", "delivery", "A", 2);
    assert.equal(
      (await app.snapshot("A")).status.fields.delivery.receivedAtMillis,
      deliveryReceivedAt,
    );
    assert.deepEqual((await app.snapshot("A")).publicationSequences, {
      order: [3],
      payment: [1],
      delivery: [2],
    });
    assert.deepEqual(await app.checkpoints(), {
      orders: 3,
      payments: 1,
      deliveries: 2,
    });
    assert.deepEqual((await app.snapshot("A")).data, updated);

    const finalSteps = [
      {
        index: 6,
        offset: 2,
        positions: { orders: 3, payments: 1, deliveries: 3 },
        field: "delivery",
        entity: "A",
        sequence: 3,
      },
      {
        index: 7,
        offset: 1,
        positions: { orders: 3, payments: 2, deliveries: 3 },
        field: "payment",
        entity: "B",
        sequence: 2,
      },
      {
        index: 8,
        offset: 3,
        positions: { orders: 3, payments: 2, deliveries: 4 },
        field: "delivery",
        entity: "B",
        sequence: 4,
      },
    ];
    for (const expected of finalSteps) {
      assert.equal(await app.emit(expected.index), expected.offset);
      await app.run();
      assert.deepEqual(await app.checkpoints(), expected.positions);
      const stored = (await app.entries()).find(
        (row) =>
          row.topic === app.inputs[expected.index].topic &&
          row.record_offset === expected.offset,
      )!;
      receipt(
        stored,
        "committed",
        expected.field,
        expected.entity,
        expected.sequence,
      );
      if (expected.index === 6)
        assert.equal(
          (await app.snapshot("A")).status.fields.delivery.freshness,
          "fresh",
        );
    }
    assert.deepEqual((await app.snapshot("A")).data, updated);
    assert.deepEqual((await app.snapshot("B")).data, complete);
    assert.deepEqual((await app.snapshot("B")).publicationSequences, {
      order: [2],
      payment: [2],
      delivery: [4],
    });
    assert.equal((await app.snapshot("B")).status.publication, "ready");
    assert.equal((await app.entries()).length, 9);
    assert.equal(app.relay.sent.length, 10);
  },
);
