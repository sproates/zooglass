/** Keep the parent alive until its operation has terminated and reaped owned children. */
export class CampaignInterrupted extends Error {
  constructor(
    readonly signal: "SIGINT" | "SIGTERM",
    cause?: unknown,
  ) {
    super(
      `Projection cost comparison interrupted by ${signal} after child cleanup`,
      {
        cause,
      },
    );
  }
}

export async function withCampaignSignals<T>(
  operation: (signal: AbortSignal) => Promise<T>,
): Promise<T> {
  const controller = new AbortController();
  let interrupted: "SIGINT" | "SIGTERM" | undefined;
  const interrupt = (signal: "SIGINT" | "SIGTERM") => {
    interrupted ??= signal;
    controller.abort(new Error(signal));
  };
  const onInterrupt = () => interrupt("SIGINT");
  const onTerminate = () => interrupt("SIGTERM");
  process.on("SIGINT", onInterrupt);
  process.on("SIGTERM", onTerminate);
  try {
    const result = await operation(controller.signal);
    if (interrupted) throw new CampaignInterrupted(interrupted);
    return result;
  } catch (cause) {
    if (interrupted && !(cause instanceof CampaignInterrupted))
      throw new CampaignInterrupted(interrupted, cause);
    throw cause;
  } finally {
    process.removeListener("SIGINT", onInterrupt);
    process.removeListener("SIGTERM", onTerminate);
  }
}
