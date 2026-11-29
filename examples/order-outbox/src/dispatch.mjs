import { createProducer, assessRequiredTargets } from "@zooglass/node";
/** One explicit episode. No timer, polling loop or restart can release a held row. */
export async function dispatchOnce(store, bearer, signal) {
  const row = store.beginDelivery();
  if (row.kind !== "pending") return row;
  let producer;
  try {
    producer = createProducer({ ...store.config, bearer });
    const result = await producer.deliver(row.publication, signal);
    let state,
      receipt = null,
      diagnostic;
    if (result.kind === "receipt") {
      const assessment = assessRequiredTargets(result.receipt, row.required);
      state =
        result.receipt.durable && assessment.status === "passed"
          ? "delivered"
          : "blocked";
      receipt = result.receipt.raw;
      diagnostic = JSON.stringify({
        kind: "receipt",
        status: result.receipt.status,
        reason: result.receipt.reason,
        durable: result.receipt.durable,
        assessment,
        attempts: result.attempts,
      });
    } else {
      state = ["accessRefused", "protocolFailure"].includes(result.reason)
        ? "blocked"
        : "held";
      receipt = result.lastProcessingFailure?.raw ?? null;
      diagnostic = JSON.stringify({
        kind: "unresolved",
        reason: result.reason,
        attempts: result.attempts,
        mayHaveSent: result.mayHaveSent,
      });
    }
    store.finishDelivery(row.id, state, receipt, diagnostic);
    return { kind: state, id: row.id };
  } finally {
    producer?.close();
    store.endDelivery();
  }
}
