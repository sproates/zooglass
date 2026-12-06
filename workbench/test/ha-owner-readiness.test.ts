import assert from "node:assert/strict";
import test from "node:test";
import { waitForReadyOwner } from "../src/ha-fixture/owner-readiness.js";

const owner = (index: number) => ({
  index,
  generation: 2n,
  incarnation: "fixture",
});

for (const paused of [0, 1]) {
  test(`successor discovery never probes deliberately paused node ${paused}`, async () => {
    const calls: number[] = [];
    const result = await waitForReadyOwner(
      2,
      async (index) => {
        calls.push(index);
        return owner(index);
      },
      undefined,
      paused,
    );
    assert.deepEqual(calls, [1 - paused]);
    assert.deepEqual(result, owner(1 - paused));
  });
}

test("ordinary discovery still considers every node after an unavailable candidate", async () => {
  const calls: number[] = [];
  const result = await waitForReadyOwner(2, async (index) => {
    calls.push(index);
    if (index === 0) throw new Error("candidate not reachable");
    return owner(index);
  });
  assert.deepEqual(calls, [0, 1]);
  assert.deepEqual(result, owner(1));
});

for (const paused of [0, 1]) {
  test(`successor retry still skips paused node ${paused} when the candidate is not ready`, async () => {
    const calls: number[] = [];
    const result = await waitForReadyOwner(
      2,
      async (index) => {
        calls.push(index);
        return calls.length === 1 ? undefined : owner(index);
      },
      undefined,
      paused,
    );
    assert.deepEqual(calls, [1 - paused, 1 - paused]);
    assert.deepEqual(result, owner(1 - paused));
  });
}

test("owner discovery preserves caller cancellation", async () => {
  const controller = new AbortController();
  const cancelled = new Error("case cancelled");
  await assert.rejects(
    waitForReadyOwner(
      2,
      async (_index, signal) => {
        controller.abort(cancelled);
        signal.throwIfAborted();
        return undefined;
      },
      controller.signal,
      0,
    ),
    (error: unknown) => error === cancelled,
  );
});

test("invalid excluded indices fail before probing a node", () => {
  for (const excluded of [-1, 2, NaN, 0.5]) {
    assert.throws(
      () =>
        waitForReadyOwner(
          2,
          async () => {
            assert.fail("invalid request reached a node");
          },
          undefined,
          excluded,
        ),
      /outside the fixture/,
    );
  }
});
