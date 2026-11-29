import { preparePublication } from "@zooglass/node";
import { command } from "./config.mjs";
import { openOwned } from "./database.mjs";
const bytes = (value) => Buffer.byteLength(value);
const maxDiagnosticBytes = 4096;
const fixedMetadataBytes = 512;
/** One retained connection owns business changes and durable delivery decisions. */
export class OrderStore {
  #db;
  #release;
  #active = false;
  #closed = false;
  constructor(path, config) {
    const owned = openOwned(path, config);
    this.#db = owned.db;
    this.#release = owned.close;
    this.config = owned.config;
    Object.freeze(this);
  }
  #idle() {
    if (this.#closed) throw new Error("Store closed");
    if (this.#active) throw new Error("Delivery is active");
  }
  apply(input) {
    this.#idle();
    const request = command(input);
    const content = JSON.stringify({
      orderId: request.orderId,
      status: request.status,
    });
    return this.#db
      .transaction(() => {
        const prior = this.#db
          .prepare("SELECT content,result FROM commands WHERE command_id=?")
          .get(request.commandId);
        if (prior) {
          if (prior.content !== content)
            throw new Error("Command identity conflict");
          return JSON.parse(prior.result);
        }
        const count = this.#db
          .prepare("SELECT count(*) AS n FROM commands")
          .get().n;
        if (count >= this.config.maxCommands)
          throw new Error(
            "Command evidence capacity reached; no new identities accepted",
          );
        const stream = [
          this.config.sourceId,
          this.config.epoch,
          request.orderId,
        ];
        const counter = this.#db
          .prepare(
            "SELECT sequence FROM stream_counters WHERE source_id=? AND epoch=? AND entity_id=?",
          )
          .get(...stream);
        if (
          !counter &&
          this.#db.prepare("SELECT count(*) AS n FROM stream_counters").get()
            .n >= this.config.maxOrders
        )
          throw new Error("Order capacity reached");
        const sequence = (counter?.sequence ?? 0) + 1;
        if (!Number.isSafeInteger(sequence))
          throw new Error("Publication sequence exhausted");
        const publication = preparePublication(
          JSON.stringify({
            sourceId: stream[0],
            epoch: stream[1],
            sourceEntityId: stream[2],
            publicationSequence: sequence,
            type: "order-status",
            payload: { orderId: request.orderId, status: request.status },
          }),
          { maxPublicationBytes: this.config.maxPublicationBytes },
        );
        const result = JSON.stringify({
          ...request,
          publicationSequence: sequence,
        });
        const required = JSON.stringify([
          {
            viewId: this.config.viewId,
            entityId: request.orderId,
            field: this.config.field,
          },
        ]);
        // Charge repeated keys in each application table and reserve maximum
        // delivery evidence. Existing order and stream rows are charged in full
        // again so their latest contents always fit this logical byte budget.
        const reserved =
          bytes(publication.bytes) +
          bytes(content) +
          bytes(result) +
          bytes(required) +
          2 * bytes(request.commandId) +
          2 * bytes(request.orderId) +
          bytes(request.status) +
          bytes(this.config.sourceId) +
          bytes(this.config.epoch) +
          this.config.maxReceiptBytes +
          maxDiagnosticBytes +
          fixedMetadataBytes;
        const retained = this.#db
          .prepare("SELECT retained_bytes FROM control WHERE id=1")
          .get().retained_bytes;
        if (retained + reserved > this.config.maxRetainedBytes)
          throw new Error("Outbox byte capacity reached");
        this.#db
          .prepare(
            "INSERT INTO orders VALUES(?,?) ON CONFLICT(order_id) DO UPDATE SET status=excluded.status",
          )
          .run(request.orderId, request.status);
        this.#db
          .prepare(
            "INSERT INTO stream_counters VALUES(?,?,?,?) ON CONFLICT(source_id,epoch,entity_id) DO UPDATE SET sequence=excluded.sequence",
          )
          .run(...stream, sequence);
        this.#db
          .prepare("INSERT INTO commands VALUES(?,?,?)")
          .run(request.commandId, content, result);
        this.#db
          .prepare(
            "INSERT INTO outbox(command_id,bytes,required,policy_version,state,reserved_bytes) VALUES(?,?,?,1,'pending',?)",
          )
          .run(request.commandId, publication.bytes, required, reserved);
        this.#db
          .prepare(
            "UPDATE control SET retained_bytes=retained_bytes+? WHERE id=1",
          )
          .run(reserved);
        return JSON.parse(result);
      })
      .immediate();
  }
  inspect() {
    this.#idle();
    const control = this.#db
      .prepare("SELECT paused,retained_bytes FROM control WHERE id=1")
      .get();
    return {
      paused: !!control.paused,
      retainedBytes: control.retained_bytes,
      orders: this.#db.prepare("SELECT * FROM orders ORDER BY order_id").all(),
      outbox: this.#db
        .prepare(
          "SELECT id,command_id,state,bytes,required,receipt,diagnostic,retries FROM outbox ORDER BY id",
        )
        .all(),
    };
  }
  pause() {
    this.#idle();
    this.#db.prepare("UPDATE control SET paused=1 WHERE id=1").run();
  }
  resume(continuity) {
    this.#idle();
    if (continuity !== this.config.continuity)
      throw new Error("Confirm reconciled application and service history");
    this.#db.prepare("UPDATE control SET paused=0 WHERE id=1").run();
  }
  retry(rowId) {
    this.#idle();
    if (!Number.isSafeInteger(rowId) || rowId < 1)
      throw new Error("Invalid outbox ID");
    this.#db
      .transaction(() => {
        const row = this.#oldest();
        if (
          !row ||
          row.id !== rowId ||
          !["held", "blocked"].includes(row.state)
        )
          throw new Error("Retry only the oldest held or blocked intent");
        if (row.retries >= Number.MAX_SAFE_INTEGER)
          throw new Error("Retry counter exhausted");
        this.#db
          .prepare(
            "UPDATE outbox SET state='pending',retries=retries+1 WHERE id=?",
          )
          .run(rowId);
      })
      .immediate();
  }
  #oldest() {
    return this.#db
      .prepare(
        "SELECT * FROM outbox WHERE state!='delivered' ORDER BY id LIMIT 1",
      )
      .get();
  }
  beginDelivery() {
    this.#idle();
    if (this.#db.prepare("SELECT paused FROM control WHERE id=1").get().paused)
      return { kind: "paused" };
    const row = this.#oldest();
    if (!row) return { kind: "idle" };
    if (row.state !== "pending") return { kind: row.state, id: row.id };
    const publication = preparePublication(row.bytes, {
      maxPublicationBytes: this.config.maxPublicationBytes,
    });
    if (row.policy_version !== 1)
      throw new Error("Unknown target policy version");
    const required = JSON.parse(row.required);
    const expected = [
      {
        viewId: this.config.viewId,
        entityId: publication.identity.sourceEntityId,
        field: this.config.field,
      },
    ];
    if (
      JSON.stringify(required) !== JSON.stringify(expected) ||
      publication.identity.sourceId !== this.config.sourceId ||
      publication.identity.epoch !== this.config.epoch
    )
      throw new Error("Stored intent differs from configured policy");
    this.#active = true;
    return { kind: "pending", id: row.id, publication, required };
  }
  finishDelivery(rowId, state, receipt, diagnostic) {
    if (this.#closed || !this.#active) throw new Error("No active delivery");
    if (
      !["held", "blocked", "delivered"].includes(state) ||
      typeof diagnostic !== "string" ||
      bytes(diagnostic) > maxDiagnosticBytes ||
      (receipt !== null &&
        (typeof receipt !== "string" ||
          bytes(receipt) > this.config.maxReceiptBytes))
    )
      throw new Error("Invalid bounded delivery evidence");
    this.#db
      .transaction(() => {
        const row = this.#oldest();
        if (!row || row.id !== rowId || row.state !== "pending")
          throw new Error("Outbox ownership changed");
        this.#db
          .prepare(
            "UPDATE outbox SET state=?,receipt=?,diagnostic=? WHERE id=?",
          )
          .run(state, receipt, diagnostic, rowId);
      })
      .immediate();
  }
  endDelivery() {
    this.#active = false;
  }
  close() {
    if (this.#closed) return;
    this.#idle();
    this.#release();
    this.#closed = true;
  }
}
