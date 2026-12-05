import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { constants } from "node:fs";
import { copyFile, readFile } from "node:fs/promises";
import test from "node:test";
import { rabbitFixture } from "./rabbitmq-support.js";

test(
  "RabbitMQ producer duplicates and older revisions respect the retained identity window",
  { timeout: 120000 },
  async (t) => {
    const app = await rabbitFixture(t);
    const first = Buffer.from(
      '{"entityId":"A","revision":20,"payload":{"value":20}}',
    );
    await app.publishBytes(first);
    await app.run();
    assert.equal(await app.count(), 0);
    const original = await app.rows();
    assert.equal(original.length, 1);
    assert.equal(original[0].state, "resolved");
    const initialView = await app.snapshot("A");
    assert.deepEqual(initialView.data, { state: { value: 20 } });
    assert.deepEqual(initialView.publicationSequences, { state: [20] });
    assert.deepEqual(app.publications, [original[0].publication]);

    // The first delivery has already been acked. This is a separate, confirmed publish.
    await app.publishBytes(first);
    assert.equal(await app.count(), 1);
    assert.match((await app.run()).stdout, /Resolved 1 delivery episodes/);
    assert.equal(await app.count(), 0);
    assert.deepEqual(app.publications, [original[0].publication]);
    assert.deepEqual(await app.rows(), original);
    assert.equal((await app.snapshot("A")).version, initialView.version);

    // With a ten-value identity window and newest revision 20, revision 11 is its inclusive floor.
    await app.publish("A", 11);
    await app.run();
    assert.equal(await app.count(), 0);
    const admitted = await app.rows();
    assert.deepEqual(
      admitted.map((row) => [row.revision, row.state]),
      [
        [20, "resolved"],
        [11, "resolved"],
      ],
    );
    const receipt = JSON.parse(admitted[1].receipt!);
    assert.equal(receipt.status, "committed");
    assert.equal(receipt.reason, "sqlite");
    assert.deepEqual(receipt.stream, {
      sourceId: "orders",
      epoch: "first",
      sourceEntityId: "A",
    });
    assert.equal(receipt.publicationSequence, 11);
    assert.equal(receipt.targets.length, 1);
    const target = receipt.targets[0];
    assert.deepEqual(
      [target.viewId, target.entityId, target.status],
      ["orders", "A", "accepted"],
    );
    assert.deepEqual(
      target.fields.map(
        (field: { field: string; status: string; changed: boolean }) => [
          field.field,
          field.status,
          field.changed,
        ],
      ),
      [["state", "accepted", false]],
    );
    const latest = await app.snapshot("A");
    assert.deepEqual(latest.data, initialView.data);
    assert.deepEqual(latest.publicationSequences, { state: [20] });

    // This revision has never been seen, so a retained-journal duplicate cannot explain its refusal.
    await app.publish("A", 10);
    await assert.rejects(app.run());
    const held = await app.rows();
    assert.deepEqual(held.slice(0, 2), admitted);
    assert.equal(held.length, 3);
    assert.deepEqual(
      [held[2].revision, held[2].state, held[2].reason],
      [10, "held", "required-evidence"],
    );
    const rejection = JSON.parse(held[2].receipt!);
    assert.deepEqual(rejection.stream, receipt.stream);
    assert.deepEqual(
      [rejection.publicationSequence, rejection.status, rejection.reason],
      [10, "rejected", "outsideRetention"],
    );
    const sent = [
      original[0].publication,
      admitted[1].publication,
      held[2].publication,
    ];
    assert.deepEqual(app.publications, sent);
    assert.equal(await app.count(), 1);
    await assert.rejects(app.run());
    assert.equal(await app.count(), 1);
    assert.deepEqual(await app.rows(), held);
    assert.deepEqual(app.publications, sent);
    const finalView = await app.snapshot("A");
    assert.deepEqual(finalView.data, latest.data);
    assert.deepEqual(
      finalView.publicationSequences,
      latest.publicationSequences,
    );
    assert.equal(finalView.version, latest.version);
  },
);

interface TargetImage {
  file: string;
  sha256: string;
}

async function digest(file: string) {
  return createHash("sha256")
    .update(await readFile(file))
    .digest("hex");
}

async function saveTarget(
  database: string,
  label: string,
): Promise<TargetImage> {
  const file = database + "." + label;
  const sha256 = await digest(database);
  await copyFile(database, file, constants.COPYFILE_EXCL);
  assert.equal(await digest(file), sha256);
  return { file, sha256 };
}

async function restoreTarget(database: string, image: TargetImage | undefined) {
  assert.ok(image);
  assert.equal(await digest(image.file), image.sha256);
  await copyFile(image.file, database);
  assert.equal(await digest(database), image.sha256);
}

test(
  "RabbitMQ target rollback requires operator reconciliation before new input",
  { timeout: 120000 },
  async (t) => {
    const app = await rabbitFixture(t);
    async function assertView(revision: number) {
      const snapshot = await app.snapshot("A");
      assert.deepEqual(snapshot.data, { state: { value: revision } });
      assert.deepEqual(snapshot.publicationSequences, { state: [revision] });
    }
    await app.publish("A", 1);
    await app.run();
    await assertView(1);
    let earlier: TargetImage | undefined;
    await app.restart(async (database) => {
      earlier = await saveTarget(database, "earlier");
    });
    await app.publish("A", 2);
    await app.run();
    await assertView(2);
    assert.equal(await app.count(), 0);
    const currentRows = await app.rows();
    assert.deepEqual(
      currentRows.map((row) => [row.entity, row.revision, row.state]),
      [
        ["A", 1, "resolved"],
        ["A", 2, "resolved"],
      ],
    );
    const committed = JSON.parse(currentRows[1].receipt!);
    assert.deepEqual(
      [committed.status, committed.reason, committed.publicationSequence],
      ["committed", "sqlite", 2],
    );
    const sent = currentRows.map((row) => row.publication);
    assert.deepEqual(app.publications, sent);
    const status = await app.status();
    let current: TargetImage | undefined;
    await app.restart(async (database) => {
      current = await saveTarget(database, "quarantined-current");
      assert.notEqual(current.sha256, earlier?.sha256);
      await restoreTarget(database, earlier);
    });

    // Only the target went backwards. The acked revision is absent from the queue and the journal still resolved it.
    await assertView(1);
    assert.deepEqual(await app.rows(), currentRows);
    assert.equal(await app.count(), 0);
    await app.publish("A", 3);
    assert.equal(await app.count(), 1);
    // The operator observed the rollback and cannot attest to the original target history.
    await assert.rejects(
      app.run("run", 1, "older-target-image"),
      (error: Error & { code?: number; stderr?: string }) =>
        error.code === 1 &&
        /Failure: IllegalArgumentException/.test(error.stderr ?? ""),
    );
    assert.equal(await app.count(), 1);
    assert.deepEqual(app.publications, sent);
    assert.deepEqual(await app.rows(), currentRows);
    assert.equal(await app.status(), status);
    await assertView(1);

    await app.restart((database) => restoreTarget(database, current));
    await assertView(2);
    await app.run();
    await assertView(3);
    assert.equal(await app.count(), 0);
    const finalRows = await app.rows();
    assert.deepEqual(finalRows.slice(0, 2), currentRows);
    assert.deepEqual(
      finalRows.map((row) => [row.revision, row.state]),
      [
        [1, "resolved"],
        [2, "resolved"],
        [3, "resolved"],
      ],
    );
    assert.deepEqual(app.publications, [...sent, finalRows[2].publication]);
  },
);
