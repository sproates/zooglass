import assert from "node:assert/strict";
import { setImmediate } from "node:timers/promises";
import test from "node:test";
import { ReplacementTestScope } from "./support/replacement-test-scope.js";

test("replacement reporting observes early derived failures and preserves the primary assertion", async () => {
  const scope = new ReplacementTestScope();
  const primary = new Error("intermediate observation assertion");
  const commandFailure = new Error("control connection lost");
  const browserClose = new Error("browser close failed");
  const hostClose = new Error("host close failed");
  const calls: string[] = [];
  let abandonedFailure: unknown;
  let commandFinished = false;

  await assert.rejects(
    scope.run(async () => {
      const command = Promise.withResolvers<void>();
      scope.observe(
        command.promise.then(() => {
          commandFinished = true;
        }),
      );
      const abandoned = scope.observe(assert.rejects(Promise.resolve()));
      command.reject(commandFailure);
      // A full turn makes an unobserved rejection fail node:test independently.
      await setImmediate();
      try {
        await abandoned.wait();
      } catch (error) {
        abandonedFailure = error;
      }
      assert.ok(abandonedFailure instanceof assert.AssertionError);
      assert.equal(commandFinished, false);
      throw primary;
    }, [
      () => {
        calls.push("browser");
        throw browserClose;
      },
      async () => {
        calls.push("host");
        await setImmediate();
        throw hostClose;
      },
    ]),
    (error: unknown) => {
      assert.ok(error instanceof AggregateError);
      assert.equal(error.cause, primary);
      assert.deepEqual(error.errors, [
        primary,
        commandFailure,
        abandonedFailure,
        browserClose,
        hostClose,
      ]);
      return true;
    },
  );
  assert.deepEqual(calls, ["browser", "host"]);
});

test("replacement cleanup settles an outstanding command after another close fails", async () => {
  const scope = new ReplacementTestScope();
  const pending = Promise.withResolvers<void>();
  const primary = new Error("assertion before command completion");
  const cancelled = new Error("host cancellation");
  const closeFailure = new Error("browser close failed");
  const calls: string[] = [];
  await assert.rejects(
    scope.run(async () => {
      scope.observe(pending.promise);
      throw primary;
    }, [
      () => {
        calls.push("browser");
        throw closeFailure;
      },
      () => {
        calls.push("host");
        pending.reject(cancelled);
      },
    ]),
    (error: unknown) => {
      assert.ok(error instanceof AggregateError);
      assert.deepEqual(error.errors, [primary, cancelled, closeFailure]);
      return true;
    },
  );
  assert.deepEqual(calls, ["browser", "host"]);
});

test("replacement explicit await rethrows a command failure once and unchanged", async () => {
  const scope = new ReplacementTestScope();
  const failure = new Error("command failed");
  await assert.rejects(
    scope.run(async () => {
      const command = scope.observe(Promise.reject(failure));
      await setImmediate();
      await command.wait();
    }, []),
    (error: unknown) => error === failure,
  );
});

test("replacement cleanup failure fails an otherwise successful test", async () => {
  const scope = new ReplacementTestScope();
  const failure = new Error("close failed");
  await assert.rejects(
    scope.run(async () => {}, [
      () => {
        throw failure;
      },
    ]),
    (error: unknown) => error === failure,
  );
});

test("replacement success keeps expected rejection and command completion assertions", async () => {
  const scope = new ReplacementTestScope();
  let completed = false;
  let closed = 0;
  await scope.run(async () => {
    const abandoned = scope.observe(
      assert.rejects(Promise.reject(new Error("old run retired"))),
    );
    const command = scope.observe(
      Promise.resolve().then(() => {
        completed = true;
      }),
    );
    await abandoned.wait();
    await command.wait();
    assert.equal(completed, true);
  }, [
    () => {
      closed++;
    },
    () => {
      closed++;
    },
  ]);
  assert.equal(closed, 2);
});
