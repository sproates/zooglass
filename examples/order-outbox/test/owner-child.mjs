import { OrderStore } from "../src/store.mjs";
import { openOwned } from "../src/database.mjs";
const [path, configText, mode] = process.argv.slice(2);
const config = JSON.parse(configText);
try {
  if (mode === "transaction") {
    const { db } = openOwned(path, config);
    db.exec("BEGIN IMMEDIATE; UPDATE orders SET status='cancelled';");
    process.on("message", () =>
      process.send({
        kind: "probe",
        count: db.prepare("SELECT count(*) AS n FROM orders").get().n,
        transaction: db.inTransaction,
      }),
    );
  } else {
    const store = new OrderStore(path, config);
    process.on("message", (m) => {
      if (m === "close") {
        store.close();
        process.exit(0);
      } else process.send({ kind: "probe", state: store.inspect() });
    });
  }
  process.send({ kind: "ready" });
} catch (error) {
  process.send({ kind: "refused", code: error.code });
  process.exitCode = 1;
}
