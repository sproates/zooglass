import type { SourcePublication } from "../../../execution/publication-receipt.js";
import { scenarioEpoch } from "../../../service/runtime-configuration.js";
import { journey, type Car } from "../continuous/journeys.js";

export type Interval = 1 | 6 | "silent";
export type Command =
  | { kind: "set"; carId: string; interval: Interval }
  | { kind: "delay"; carId: string }
  | { kind: "restore" };

interface Feed {
  path: ReturnType<typeof journey>;
  interval: Interval;
  nextTick: number;
  publicationSequence: number;
  held?: { tick: number; message: SourcePublication };
  released?: { report: number; after: number };
}

function setIntervalAt(feed: Feed, interval: Interval, tick: number) {
  if (feed.interval !== interval) {
    feed.interval = interval;
    feed.nextTick = tick;
  }
}

function sample(feed: Feed, entityId: string, tick: number): SourcePublication {
  const [latitude, longitude] = feed.path.position(tick);
  return {
    sourceId: "fleet",
    epoch: scenarioEpoch,
    entityId,
    type: "position",
    publicationSequence: ++feed.publicationSequence,
    payload: {
      sequence: tick + 1,
      latitude,
      longitude,
      observedAt: Date.now(),
    },
  };
}

/** One caller drives ticks. publish must resolve only after a checked receipt. */
export function fleetReporting(
  cars: Car[],
  publish: (event: SourcePublication) => Promise<void>,
) {
  const feeds = new Map<string, Feed>();
  for (const car of cars) {
    feeds.set(car.id, {
      path: journey(car),
      interval: 1,
      nextTick: 0,
      publicationSequence: 0,
    });
  }
  let tick = 0;
  let pending: Command | undefined;
  let running = false;
  let failed = false;

  function request(command: Command) {
    if (failed || tick === 0) {
      return "unavailable";
    }
    if (pending) {
      return "busy";
    }
    if (command.kind === "restore") {
      if ([...feeds.values()].some((feed) => feed.held)) {
        return "holding";
      }
    } else {
      const feed = feeds.get(command.carId);
      if (!feed) {
        return "unknown-car";
      }
      if (feed.held) {
        return "holding";
      }
      if (command.kind === "delay" && feed.interval !== 1) {
        return "requires-every-tick";
      }
    }
    pending = { ...command };
    return "accepted";
  }

  // Apply to the whole fleet before awaiting any receipt. A request during
  // delivery can only affect the following tick, even for the last car.
  function apply(command: Command) {
    if (command.kind === "restore") {
      for (const feed of feeds.values()) {
        setIntervalAt(feed, 1, tick);
      }
      return;
    }
    const feed = feeds.get(command.carId)!;
    if (command.kind === "set") {
      setIntervalAt(feed, command.interval, tick);
    } else {
      feed.held = { tick, message: sample(feed, command.carId, tick) };
    }
  }

  async function deliver(carId: string, feed: Feed) {
    if (feed.interval === "silent" || tick < feed.nextTick) {
      return;
    }
    feed.nextTick = tick + feed.interval;
    if (feed.held) {
      if (tick === feed.held.tick) {
        return;
      }
      if (tick === feed.held.tick + 5) {
        await publish(feed.held.message);
        feed.released = { report: feed.held.tick + 1, after: tick };
        delete feed.held;
      }
    }
    await publish(sample(feed, carId, tick));
  }

  async function step() {
    if (running || failed) {
      throw new Error("Fleet tick already running or producer failed.");
    }
    running = true;
    try {
      if (pending) {
        apply(pending);
        pending = undefined;
      }
      for (const [id, feed] of feeds) {
        await deliver(id, feed);
      }
      tick++;
    } catch (error) {
      failed = true;
      throw error;
    } finally {
      running = false;
    }
  }

  function state() {
    return {
      ready: tick > 0 && !failed,
      pending: pending && { ...pending },
      effectiveTick: pending && (running ? tick + 1 : tick),
      feeds: Array.from(feeds, ([carId, feed]) => ({
        carId,
        interval: feed.interval,
        heldReport: feed.held && feed.held.tick + 1,
        released: feed.released && { ...feed.released },
      })),
    };
  }

  return { request, step, state };
}
