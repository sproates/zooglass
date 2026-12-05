import assert from "node:assert/strict";
import test from "node:test";
import { mixedExample } from "./mixed-orders-support.js";
import { until } from "./rabbitmq-support.js";

function accepted(
  raw: string | null,
  source: string,
  entity: string,
  field: string,
  sequence: number,
  duplicate = false,
) {
  assert.ok(raw);
  const value = JSON.parse(raw);
  assert.equal(value.status, duplicate ? "duplicate" : "committed");
  assert.equal(value.reason, duplicate ? "alreadyCommitted" : "sqlite");
  assert.deepEqual(value.stream, {
    sourceId: source,
    epoch: "example-1",
    sourceEntityId: entity,
  });
  assert.equal(value.publicationSequence, sequence);
  assert.equal(value.targets.length, 1);
  const target = value.targets[0];
  assert.equal(target.viewId, "orders");
  assert.equal(target.entityId, entity);
  assert.equal(target.status, "accepted");
  assert.deepEqual(
    target.fields.map((f: { field: string; status: string }) => [
      f.field,
      f.status,
    ]),
    [[field, "accepted"]],
  );
}

test(
  "Kafka orders and RabbitMQ payments recover independently into one view",
  { timeout: 240000 },
  async (t) => {
    const app = await mixedExample(t);
    assert.equal(await app.emit(0), 0);
    await app.run();
    assert.equal(await app.checkpoint(), 1);
    const partial = await app.rabbit.snapshot("A");
    assert.deepEqual(partial.data, { order: { status: "placed" } });
    assert.equal(partial.status.publication, "partial");
    assert.deepEqual(partial.status.missingFields, ["payment"]);
    accepted((await app.entries())[0].receipt, "orders", "A", "order", 1);

    await app.emit(1);
    await app.rabbit.run();
    const paid = await app.rabbit.snapshot("A");
    assert.deepEqual(paid.data, {
      order: { status: "placed" },
      payment: { status: "paid" },
    });
    assert.equal(paid.status.publication, "ready");
    accepted(
      (await app.rabbit.rows())[0].receipt,
      "payments",
      "A",
      "payment",
      1,
    );

    // Hold a real Kafka receipt. RabbitMQ must still make independent progress.
    const held = app.relay.holdNext();
    assert.equal(await app.emit(2), 1);
    const originalKafkaSend = app.relay.sent.length;
    const kafka = app.launch();
    const receipt = await Promise.race([
      held,
      kafka.done.then(() => {
        throw new Error("Kafka exited before fault: " + kafka.error());
      }),
    ]);
    accepted(receipt, "orders", "A", "order", 2);
    kafka.child.kill("SIGKILL");
    assert.deepEqual(await kafka.done, [null, "SIGKILL"]);
    const pendingKafka = (await app.entries())[1];
    assert.equal(pendingKafka.state, "pending");
    assert.ok(app.relay.sent.length > originalKafkaSend);
    for (const bytes of app.relay.sent.slice(originalKafkaSend))
      assert.equal(bytes, pendingKafka.publication);
    assert.equal(await app.checkpoint(), 1);
    await app.emit(3);
    await app.rabbit.run();
    assert.deepEqual((await app.rabbit.snapshot("B")).data, {
      payment: { status: "paid" },
    });
    assert.equal(
      (await app.rabbit.snapshot("B")).status.publication,
      "partial",
    );
    assert.equal(await app.checkpoint(), 1);
    await app.rabbit.restart();
    const sentBefore = app.relay.sent.length;
    app.relay.release();
    await app.run();
    assert.equal(await app.checkpoint(), 2);
    assert.ok(app.relay.sent.length > sentBefore);
    for (const bytes of app.relay.sent.slice(sentBefore))
      assert.equal(bytes, pendingKafka.publication);
    accepted((await app.entries())[1].receipt, "orders", "A", "order", 2, true);

    // Existing payment remains visible when freshness expires; it does not block orders.
    const deadline = Date.now() + 25000;
    while (
      (await app.rabbit.snapshot("A")).status.fields.payment.freshness !==
      "stale"
    ) {
      assert.ok(Date.now() < deadline, "Payment never became stale");
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    assert.deepEqual((await app.rabbit.snapshot("A")).data, {
      order: { status: "packed" },
      payment: { status: "paid" },
    });

    const stalePayment = (await app.rabbit.snapshot("A")).status.fields.payment;
    assert.ok(Number.isSafeInteger(stalePayment.receivedAtMillis));
    app.rabbit.dropReceipts(true);
    const before = app.rabbit.receipts.length;
    await app.emit(4);
    const originalRabbitSend = app.rabbit.publications.length;
    const rabbit = app.rabbit.launch();
    await until(
      async () => app.rabbit.receipts.length > before,
      "No committed RabbitMQ receipt",
    );
    accepted(app.rabbit.receipts.at(-1)!, "payments", "A", "payment", 2);
    rabbit.child.kill("SIGKILL");
    assert.deepEqual(await rabbit.done, [null, "SIGKILL"]);
    const pendingRabbit = (await app.rabbit.rows()).find(
      (r) => r.entity === "A" && r.revision === 2,
    )!;
    assert.equal(pendingRabbit.state, "pending");
    assert.ok(app.rabbit.publications.length > originalRabbitSend);
    for (const bytes of app.rabbit.publications.slice(originalRabbitSend))
      assert.equal(bytes, pendingRabbit.publication);
    const refreshed = (await app.rabbit.snapshot("A")).status.fields.payment;
    assert.equal(refreshed.freshness, "fresh");
    assert.ok(refreshed.receivedAtMillis > stalePayment.receivedAtMillis);
    assert.equal(await app.emit(5), 2);
    await app.run();
    assert.equal(await app.checkpoint(), 3);
    assert.equal((await app.rabbit.snapshot("B")).status.publication, "ready");
    await until(
      async () => (await app.rabbit.count()) === 1,
      "Unacknowledged payment did not return",
    );
    const receivedAt = (await app.rabbit.snapshot("A")).status.fields.payment
      .receivedAtMillis;
    assert.ok(Number.isSafeInteger(receivedAt) && receivedAt > 0);
    await app.rabbit.restart();
    const rabbitSentBefore = app.rabbit.publications.length;
    app.rabbit.dropReceipts(false);
    await app.rabbit.run();
    assert.equal(await app.rabbit.count(), 0);
    assert.ok(app.rabbit.publications.length > rabbitSentBefore);
    for (const bytes of app.rabbit.publications.slice(rabbitSentBefore))
      assert.equal(bytes, pendingRabbit.publication);
    const recovered = (await app.rabbit.rows()).find(
      (r) => r.entity === "A" && r.revision === 2,
    )!;
    accepted(recovered.receipt, "payments", "A", "payment", 2, true);
    const a = await app.rabbit.snapshot("A"),
      b = await app.rabbit.snapshot("B");
    assert.deepEqual(a.data, {
      order: { status: "packed" },
      payment: { status: "refunded" },
    });
    assert.deepEqual(a.publicationSequences, { order: [2], payment: [2] });
    assert.equal(a.status.fields.payment.receivedAtMillis, receivedAt);
    assert.deepEqual(b.data, {
      order: { status: "placed" },
      payment: { status: "paid" },
    });
    assert.deepEqual(b.publicationSequences, { order: [3], payment: [1] });
    assert.equal(a.status.publication, "ready");
    assert.equal(b.status.publication, "ready");
  },
);
