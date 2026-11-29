import { OrderStore } from "../src/store.mjs";
import { dispatchOnce } from "../src/dispatch.mjs";
class InterruptedStore extends OrderStore {
  finishDelivery(id, state, receipt, diagnostic) {
    process.send({ kind: "before-save", id, state, receipt, diagnostic });
    // Test-only crash barrier, before application receipt evidence is written.
    // Bound this test fixture's lifetime if its parent dies first.
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 60000);
    throw new Error("Parent did not end the crash fixture");
  }
}
const [path, configText] = process.argv.slice(2);
const store = new InterruptedStore(path, JSON.parse(configText));
try {
  await dispatchOnce(store, process.env.ZOOGLASS_OPERATOR_TOKEN);
} finally {
  store.close();
}
