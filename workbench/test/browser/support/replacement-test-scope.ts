/** Test-only ownership of pending assertions and teardown in the replacement proof. */
export class ReplacementTestScope {
  private readonly pending: Promise<PromiseSettledResult<unknown>>[] = [];

  observe<T>(command: Promise<T>) {
    // Observe the derived promise immediately, without swallowing its outcome.
    const settled = command.then(
      (value): PromiseSettledResult<T> => ({ status: "fulfilled", value }),
      (reason): PromiseSettledResult<T> => ({ status: "rejected", reason }),
    );
    this.pending.push(settled);
    return {
      async wait() {
        const result = await settled;
        if (result.status === "rejected") throw result.reason;
        return result.value;
      },
    };
  }

  async run(body: () => Promise<void>, close: (() => unknown)[]) {
    const failures: unknown[] = [];
    const retain = (error: unknown) => {
      if (!failures.includes(error)) failures.push(error);
    };
    try {
      await body();
    } catch (error) {
      retain(error);
    }

    // Start both closes even if one throws synchronously. Closing the host
    // cancels pending commands, so settle commands only after starting cleanup.
    const closed = await Promise.allSettled(
      close.map((action) => Promise.resolve().then(action)),
    );
    const commands = await Promise.all(this.pending);
    for (const result of [...commands, ...closed]) {
      if (result.status === "rejected") retain(result.reason);
    }
    if (failures.length === 1) throw failures[0];
    if (failures.length > 1) {
      throw new AggregateError(
        failures,
        "Bridge replacement failed; primary error is first, followed by pending command and cleanup failures.",
        { cause: failures[0] },
      );
    }
  }
}
