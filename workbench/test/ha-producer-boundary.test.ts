import assert from "node:assert/strict";
import { performance } from "node:perf_hooks";
import test from "node:test";
import { HaProducer } from "../src/service/ha/producer.js";
import { Ownership } from "../src/service/ha/ownership.js";
import {
  deferred,
  publication,
  TestChannel,
  TestTransport,
  wire,
} from "./helpers/ha.js";

for (const boundary of [
  "hello completion",
  "ownership notification",
] as const) {
  for (const stop of ["cancellation", "deadline"] as const) {
    test(`producer sends nothing after ${stop} at ${boundary}`, async (t) => {
      let now = 0;
      t.mock.method(performance, "now", () => now);
      const source = new TestChannel(),
        ownership = new Ownership(),
        waiting = deferred<void>(),
        next = source.next.bind(source);
      t.mock.method(source, "next", (signal: AbortSignal) => {
        const result = next(signal);
        waiting.resolve();
        return result;
      });
      const producer = new HaProducer({
        origins: ["https://candidate.test"],
        transport: new TestTransport([source]),
        ownership,
        maxBytes: 16384,
        episodeMillis: 40,
        stepMillis: 20,
      });
      t.after(() => producer.close());
      const invalidate = () => {
        if (stop === "cancellation") producer.close();
        else now = 40;
      };
      if (boundary === "ownership notification")
        t.after(ownership.listen(invalidate));
      const result = producer.publish(publication);
      await waiting.promise;
      // Fulfil the hello first, then invalidate before its await continuation.
      source.push(wire("hello"));
      if (boundary === "hello completion") invalidate();
      assert.equal((await result).status, "unresolved");
      assert.deepEqual(source.sent, []);
      assert.equal(producer.retained?.bytes, publication);
      assert.equal(source.closed, true);
      if (boundary === "hello completion") {
        assert.equal(ownership.incarnation, undefined);
        assert.equal(producer.retained?.incarnation, undefined);
      }
    });
  }
}

test("restored publications require their original incarnation before any connection", () => {
  const transport = new TestTransport();
  assert.throws(
    () =>
      new HaProducer({
        origins: ["https://candidate.test"],
        transport,
        ownership: new Ownership(),
        maxBytes: 16384,
        retained: { bytes: publication },
      }),
    /Restored publication requires an incarnation pin/,
  );
  assert.deepEqual(transport.connections, []);
});
