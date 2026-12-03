import assert from "node:assert/strict";
import test from "node:test";
import { CheckpointGate, KafkaFrames } from "./kafka-checkpoint-relay.js";

function request(api: number, correlation: number) {
  const frame = Buffer.alloc(12);
  frame.writeInt32BE(8, 0);
  frame.writeInt16BE(api, 4);
  frame.writeInt32BE(correlation, 8);
  return frame;
}
function response(correlation: number) {
  const frame = Buffer.alloc(8);
  frame.writeInt32BE(4, 0);
  frame.writeInt32BE(correlation, 4);
  return frame;
}

test("Kafka frame relay preserves fragmented and coalesced frames and refuses invalid lengths", () => {
  const a = request(8, 41),
    b = request(9, 42),
    accepted: Buffer[] = [];
  const reader = new KafkaFrames((frame) => accepted.push(frame));
  const wire = Buffer.concat([a, b]);
  for (const [start, end] of [
    [0, 2],
    [2, 5],
    [5, 17],
    [17, wire.length],
  ])
    reader.push(wire.subarray(start, end));
  assert.deepEqual(accepted, [a, b]);
  for (const size of [-1, 3, 1048577]) {
    const bad = Buffer.alloc(4);
    bad.writeInt32BE(size);
    assert.throws(() => new KafkaFrames(() => {}).push(bad), /bound/);
  }
});

test("Checkpoint gate blocks every pre-commit retry and correlates lost replies per connection", () => {
  let before = 0,
    after = 0;
  const held = new CheckpointGate("before-commit", () => before++);
  assert.equal(held.connection().request(request(8, 1)), false);
  assert.equal(held.connection().request(request(8, 2)), false);
  assert.equal(before, 2);
  const gate = new CheckpointGate("lost-response", () => after++);
  const first = gate.connection(),
    second = gate.connection();
  assert.equal(first.request(request(9, 42)), true);
  assert.equal(first.request(request(8, 42)), true);
  assert.equal(second.response(response(42)), true);
  assert.equal(first.response(response(43)), true);
  assert.equal(after, 0);
  assert.equal(first.response(response(42)), false);
  assert.equal(after, 1);
  assert.equal(first.request(request(8, 43)), false);
  assert.equal(second.request(request(8, 44)), false);
});
