import assert from "node:assert/strict";
import test from "node:test";
import {
  Decimal,
  approximate,
  toSafeInteger,
} from "../dist/browser/zooglass-browser.js";
import { setup, order, ack, update } from "./socket.mjs";

function raw(data, version = "1") {
  return JSON.stringify(update())
    .replace('"version":0', '"version":' + version)
    .replace('"data":{}', '"data":' + data);
}

test("keep exact versions and immutable decimals, including prototype-like keys", (t) => {
  const { open, state } = setup(t);
  const socket = open();
  socket.receive(ack());
  socket.onmessage({
    data: raw(
      '{"__proto__":[9007199254740993,1.2300,1e2,1e400,1.00000000000000001],"constructor":null}',
      "9007199254740992",
    ),
  });
  const { data } = state().resources[0].current;
  assert.equal(Object.getPrototypeOf(data), null);
  const values = data.__proto__;
  assert.equal(data.constructor, null);
  assert.ok(Object.isFrozen(values));
  assert.ok(values.every((v) => v instanceof Decimal && Object.isFrozen(v)));
  assert.equal(values[0].text, "9007199254740993");
  assert.equal(values[1].text, "1.23");
  assert.equal(approximate(values[1]), 1.23);
  assert.equal(toSafeInteger(values[2]), 100);
  assert.throws(() => toSafeInteger(values[0]), RangeError);
  assert.throws(() => toSafeInteger(values[4]), RangeError);
  assert.throws(() => approximate(values[3]), RangeError);
  socket.onmessage({ data: raw("{}", "9007199254740993") });
  assert.equal(state().resources[0].current.version, 9007199254740993n);
});

test("retain facts, empty history, source evidence and progress without inventing sequences", (t) => {
  const { open, state } = setup(t);
  const socket = open();
  socket.receive(ack());
  const message = update();
  message.data = { history: [], facts: [] };
  message.provenance = {
    history: { sourceId: "sales", epoch: "run", sourceEntityId: "x" },
  };
  message.publicationSequences = { history: [] };
  message.status.fields = {
    facts: {
      freshness: "absent",
      receivedAtMillis: null,
      inputs: ["sales"],
      facts: { minimumBirthSequence: 1, retainedCount: 0, activeCount: 0 },
    },
  };
  message.status.inputs = {
    sales: {
      state: "observed",
      mode: "contiguousSequence",
      epoch: "run",
      sourceEntityId: "x",
      startSequence: 1,
      observedThrough: 3,
      watermarkThrough: 3,
      completeThrough: null,
      completeness: "incomplete",
      admissionFloor: 1,
      sourceContractViolated: false,
      missingRanges: [{ from: 1, through: 2, status: "confirmed" }],
    },
  };
  socket.receive(message);
  const snapshot = state().resources[0].current;
  assert.equal(snapshot.status.fields.facts.facts.activeCount, 0n);
  assert.equal(snapshot.provenance.history.sourceEntityId, "x");
  assert.equal(snapshot.status.inputs.sales.missingRanges[0].through, 2n);
  assert.equal(snapshot.status.inputs.sales.completeThrough, null);
  assert.deepEqual(snapshot.publicationSequences.history, []);
  assert.equal(snapshot.publicationSequences.facts, undefined);
  assert.throws(
    () => (snapshot.status.inputs.sales.missingRanges[0].through = 4n),
  );
});

for (const [label, data, issue = "protocol"] of [
  ["binary", new ArrayBuffer(1)],
  ["duplicate", raw('{"a":1,"\\u0061":2}')],
  ["surrogate", raw('{"a":"\\ud800"}')],
  ["depth", raw('{"a":' + "[".repeat(64) + "]".repeat(64) + "}")],
  ["token", raw('{"a":1e' + "0".repeat(4096) + "}")],
  ["decimal", raw('{"a":1e4096}')],
  ["fraction", raw("{}", "1.5")],
  ["negative version", raw("{}", "-1")],
  ["long overflow", raw("{}", "9223372036854775808")],
  [
    "sequence overflow",
    JSON.stringify({
      ...update(1),
      publicationSequences: { x: [9007199254740992] },
    }),
  ],
  ["missing metadata", JSON.stringify({ ...update(1), status: {} })],
  [
    "bad status",
    JSON.stringify({
      ...update(1),
      status: { ...update().status, publication: "done" },
    }),
  ],
  ["byte limit", raw('{"x":"' + "é".repeat(524288) + '"}'), "size"],
  [
    "expanded budget",
    raw('{"x":[' + Array(256).fill("1e4095").join(",") + "]}"),
    "size",
  ],
]) {
  test(label + " rejects the candidate and clears prior state", (t) => {
    const { open, state } = setup(t);
    const s = open();
    s.receive(ack());
    s.receive(update());
    s.onmessage({ data });
    assert.equal(state().issue, issue);
    assert.equal(state().resources[0].current, null);
  });
}

test("count retained wire bytes across pairs and reclaim the replaced entry", (t) => {
  const pairs = Array.from({ length: 9 }, (_, i) => ({
    ...order,
    entityId: String(i),
  }));
  const { open, state } = setup(t, pairs);
  const socket = open();
  const full = (pair, v) => JSON.stringify(update(v, pair)).padEnd(1024 * 1024);
  for (const pair of pairs.slice(0, 8)) {
    socket.receive(ack(pair));
    socket.onmessage({ data: full(pair, 0) });
  }
  socket.onmessage({ data: full(pairs[0], 1) });
  assert.equal(state().pendingCount, 1);
  socket.receive(ack(pairs[8]));
  socket.receive(update(0, pairs[8]));
  assert.equal(state().issue, "capacity");
  assert.equal(state().pendingCount, 9);
});
