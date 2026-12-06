import { waitUntil } from "./requests.js";

export interface ReadyOwner {
  index: number;
  generation: bigint;
  incarnation: string;
}

/** Do not spend an HTTP deadline probing a process this fixture deliberately paused. */
export function waitForReadyOwner(
  nodeCount: number,
  probe: (
    index: number,
    signal: AbortSignal,
  ) => Promise<ReadyOwner | undefined>,
  signal?: AbortSignal,
  excludedIndex?: number,
): Promise<ReadyOwner> {
  if (
    excludedIndex !== undefined &&
    (!Number.isInteger(excludedIndex) ||
      excludedIndex < 0 ||
      excludedIndex >= nodeCount)
  ) {
    throw new Error("Excluded owner index is outside the fixture");
  }
  return waitUntil(async (deadline) => {
    for (let index = 0; index < nodeCount; index++) {
      if (index === excludedIndex) continue;
      try {
        const owner = await probe(index, deadline);
        if (owner !== undefined) return owner;
      } catch {
        // Candidates can be unavailable while a takeover is in progress.
        deadline.throwIfAborted();
      }
    }
    return undefined;
  }, signal);
}
