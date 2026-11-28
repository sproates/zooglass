import assert from "node:assert/strict";
import test from "node:test";
import { Ownership } from "../src/service/ha/ownership.js";
import { HaViewer } from "../src/service/ha/viewer.js";
import type { ViewerEvent } from "../src/service/ha/viewer-state.js";
import {
  deferred,
  incarnation,
  resource,
  TestTransport,
  viewerChannel,
} from "./helpers/ha.js";

test("explicit viewer retry keeps the generation watermark and reopens desired resources after exhaustion", async (t) => {
  const ownership = new Ownership();
  const original = viewerChannel("7");
  const transport = new TestTransport([original]);
  const events: ViewerEvent[] = [];
  const unavailable = deferred<void>();
  const settings = {
    origins: ["https://first.test", "https://second.test"],
    transport,
    ownership,
    maxBytes: 16384,
    maxResources: 1,
    stepMillis: 500,
    episodeMillis: 1200,
    onEvent: (event: ViewerEvent) => events.push(event),
    onUnavailable: () => unavailable.resolve(),
  };
  const desired = [resource];
  const viewer = new HaViewer(settings);
  t.after(() => viewer.close());
  const starting = viewer.start(desired);
  assert.throws(() => viewer.start(desired), /already started or closed/);
  await starting;
  original.close();
  await unavailable.promise;
  await viewer.close();
  assert.throws(() => viewer.start(desired), /already started or closed/);
  assert.equal(ownership.incarnation, incarnation);
  assert.equal(ownership.generation, 7n);

  const stale = viewerChannel("6");
  const successor = viewerChannel("8");
  transport.channels.push(stale, successor);
  const replacement = new HaViewer(settings);
  t.after(() => replacement.close());
  await replacement.start(desired);
  assert.deepEqual(stale.sent, []);
  assert.equal(stale.closed, true);
  assert.equal(ownership.incarnation, incarnation);
  assert.equal(ownership.generation, 8n);
  assert.deepEqual(
    successor.sent.map((value) => JSON.parse(value)),
    [{ action: "subscribe", subscription: "1", ...resource }],
  );
  assert.equal(events.filter((event) => event.type === "snapshot").length, 2);
  assert.equal(events.at(-1)?.type, "snapshot");
});
