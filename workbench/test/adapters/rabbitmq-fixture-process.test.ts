import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import { RabbitFixtureCleanup } from "./rabbitmq-fixture-process.js";

function fixtureContext() {
  const timeout = new AbortController();
  let finish!: () => Promise<void>;
  const context = {
    signal: timeout.signal,
    after(hook: () => Promise<void>) {
      finish = hook;
    },
  } as TestContext;
  return {
    cleanup: new RabbitFixtureCleanup(context),
    timeout,
    finish: () => finish(),
  };
}

test("a resource reported after timeout cleanup completes is still released", async () => {
  const { cleanup, timeout, finish } = fixtureContext();
  let releases = 0;
  timeout.abort(new Error("fixture timeout"));
  await finish();
  await cleanup.after(() => {
    releases++;
  });
  assert.equal(releases, 1);
});

test("timeout waits for a starting replacement and releases it before its dependencies", async () => {
  const { cleanup, timeout, finish } = fixtureContext();
  const events: string[] = [];
  await cleanup.after(() => {
    events.push("directory");
  });
  const gate = Promise.withResolvers<void>();
  const replacement = cleanup.acquiring(async () => {
    await gate.promise;
    await cleanup.after(() => {
      events.push("replacement service");
    });
  });
  const timeoutError = new Error("fixture timeout");
  timeout.abort(timeoutError);
  const closing = finish();
  await new Promise<void>((resolve) => setImmediate(resolve));
  assert.deepEqual(
    events,
    [],
    "dependencies closed during service acquisition",
  );
  const refused = assert.rejects(replacement, timeoutError);
  gate.resolve();
  await refused;
  await closing;
  assert.deepEqual(events, ["replacement service", "directory"]);
  await assert.rejects(
    cleanup.acquiring(async () => {
      assert.fail("started after timeout");
    }),
    timeoutError,
  );
});
