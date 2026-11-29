import assert from "node:assert/strict";
import { EventEmitter, once } from "node:events";
import type WebSocket from "ws";
import { setTimeout as delay } from "node:timers/promises";
import { Precomputed } from "./precomputed.js";
import { Connections } from "../connections.js";
import {
  activeEntities,
  residentEntities,
  entity,
  payload,
  protocol,
  source,
  verifySnapshot,
  type Shape,
} from "./workload.js";

interface Pending {
  sequence: number;
  socket: number;
  sent: number;
  receipt?: number;
  update?: number;
  version?: number;
  updateVersion?: number;
}
export interface Boundary {
  beforeSeed?(): Promise<void>;
  start?(): Promise<void>;
  end?(): Promise<void>;
}
/** Same bounded source/viewer driver for a real service and the calibration fixture. */
export async function drive(
  baseUrl: string,
  shape: Shape,
  signal: AbortSignal,
  boundary?: Boundary,
) {
  const cache =
    shape === "balanced-history" ? new Precomputed(shape) : undefined;
  const connections = new Connections(signal);
  const progress = new EventEmitter();
  const batchAbort = new AbortController();
  const waitSignal = AbortSignal.any([signal, batchAbort.signal]);
  const pending = new Map<string, Pending>();
  const sequences = new Map<string, number>();
  const versions = new Set<number>();
  const latestVersions = new Map<string, number>();
  const active = activeEntities(shape);
  const subscribed = new Set<string>();
  const baselines = new Set<string>();
  const latencies: number[] = [],
    fanouts: number[] = [];
  const dispatchDelays: number[] = [];
  const lastCredit = new Map<number, number>();
  let sentBytes = 0,
    receiptBytes = 0,
    maxPending = 0;
  let measured = false,
    receiptCount = 0,
    frameCount = 0,
    measuredBytes = 0;
  const wait = async (done: () => boolean) => {
    while (!done()) {
      connections.check();
      try {
        await once(progress, "change", {
          signal: AbortSignal.any([waitSignal, AbortSignal.timeout(10000)]),
        });
      } catch (cause) {
        connections.check();
        throw cause;
      }
    }
    connections.check();
  };
  const settle = (id: string, p: Pending) => {
    if (
      p.receipt === undefined ||
      (subscribed.has(id) && p.update === undefined)
    )
      return;
    if (subscribed.has(id)) assert.equal(p.updateVersion, p.version);
    if (measured) {
      latencies.push(p.receipt - p.sent);
      fanouts.push(p.update! - p.sent);
      lastCredit.set(p.socket, Math.max(p.receipt, p.update!));
    }
    latestVersions.set(id, p.version!);
    pending.delete(id);
    progress.emit("change");
  };
  try {
    const sockets: WebSocket[] = [];
    for (let socket = 0; socket < protocol.sourceSockets; socket++) {
      sockets.push(
        await connections.open(
          baseUrl.replace("http:", "ws:") + "/events",
          (raw, at, bytes) => {
            const r = raw as {
                stream: { sourceEntityId: string };
                status: string;
                reason: string;
                publicationSequence: number;
                version: number;
                changedViews: string[];
                targets: unknown;
              },
              id = r.stream?.sourceEntityId;
            const p = pending.get(id);
            assert(p, "Unexpected receipt");
            assert.equal(p.receipt, undefined);
            assert.equal(r.status, "applied");
            assert.equal(r.reason, "memory");
            assert.deepEqual(r.stream, source(id));
            assert.equal(r.publicationSequence, p.sequence);
            assert(
              Number.isSafeInteger(r.version) &&
                r.version > 0 &&
                !versions.has(r.version),
            );
            versions.add(r.version);
            p.version = r.version;
            assert.equal(p.socket, socket);
            p.receipt = at;
            assert.deepEqual(r.changedViews, ["state"]);
            assert.deepEqual(r.targets, [
              {
                viewId: "state",
                entityId: id,
                status: "accepted",
                reason: null,
                changedFields: ["value"],
                fields: [
                  {
                    field: "value",
                    status: "accepted",
                    reason: null,
                    changed: true,
                  },
                ],
              },
            ]);
            if (measured) {
              receiptCount++;
              receiptBytes += bytes;
            }
            settle(id, p);
          },
        ),
      );
    }
    const send = (index: number) => {
      const id = entity(index),
        sequence = (sequences.get(id) ?? 0) + 1;
      assert(!pending.has(id));
      sequences.set(id, sequence);
      const event = {
        ...source(id),
        publicationSequence: sequence,
        type: "value",
        payload: cache ? cache.value(id, sequence) : payload(id, sequence),
      };
      const socket = index % sockets.length;
      const wire = JSON.stringify(event);
      const sent = performance.now();
      pending.set(id, { sequence, socket, sent });
      if (measured) {
        const credit = lastCredit.get(socket);
        if (credit !== undefined) dispatchDelays.push(sent - credit);
        sentBytes += Buffer.byteLength(wire);
        maxPending = Math.max(maxPending, pending.size);
      }
      sockets[socket].send(wire, (error) => {
        if (error) connections.fail(error);
      });
    };
    await boundary?.beforeSeed?.();
    // Sequential preseed is outside the timer; all shapes retain the same untouched cold population.
    for (let index = 0; index < residentEntities(shape); index++) {
      for (let n = 0; n < (index < active ? protocol.seedPerActive : 1); n++) {
        send(index);
        await wait(() => !pending.size);
      }
    }
    const viewer = await connections.open(
      baseUrl.replace("http:", "ws:") + "/views/live",
      (raw, at, bytes) => {
        const f = raw as { type: string; entityId: string; version: number },
          id = f.entityId;
        if (f.type === "subscribed") {
          assert.deepEqual(f, {
            type: "subscribed",
            viewId: "state",
            entityId: id,
            recovery: "freshSnapshot",
          });
          assert(baselines.has(id));
          assert(!subscribed.has(id));
          subscribed.add(id);
          return;
        }
        assert.equal(f.type, "view-update");
        assert(subscribed.has(id));
        const p = pending.get(id);
        const sequence = p?.sequence ?? sequences.get(id)!;
        const expected = cache?.prefix(id, sequence);
        verifySnapshot(shape, id, sequence, f, expected);
        if (baselines.has(id)) {
          assert.equal(f.version, latestVersions.get(id));
          baselines.delete(id);
          progress.emit("change");
          return;
        }
        assert(p, "Unexpected update");
        assert.equal(p.update, undefined);
        assert(f.version > latestVersions.get(id)!);
        p.update = at;
        p.updateVersion = f.version;
        if (measured) {
          frameCount++;
          measuredBytes += bytes;
        }
        settle(id, p);
      },
    );
    for (let index = 0; index < active; index++) {
      const id = entity(index);
      baselines.add(id);
      viewer.send(
        JSON.stringify({ action: "subscribe", viewId: "state", entityId: id }),
      );
    }
    await wait(() => !baselines.size);
    const batch = async (count: number) => {
      // At most one outstanding request per source connection; receipt AND viewer provide credit.
      const perSocket = Array.from(
        { length: protocol.sourceSockets },
        () => [] as number[],
      );
      for (let n = 0; n < count; n++) {
        const index = n % active;
        perSocket[index % perSocket.length].push(index);
      }
      await Promise.all(
        perSocket.map(async (indexes) => {
          for (const index of indexes) {
            send(index);
            await wait(() => !pending.has(entity(index)));
          }
        }),
      );
    };
    await batch(protocol.warmup);
    await boundary?.start?.();
    const guardStartEpochMs = Date.now();
    await delay(100, undefined, { signal });
    measured = true;
    const beginCpu = process.cpuUsage();
    const startEpochMs = Date.now(),
      start = performance.now();
    await batch(protocol.publications);
    const elapsedMs = performance.now() - start,
      endEpochMs = Date.now();
    const clientCpu = process.cpuUsage(beginCpu);
    measured = false;
    await delay(100, undefined, { signal });
    const guardEndEpochMs = Date.now();
    await boundary?.end?.();
    for (let index = 0; index < active; index++) {
      const id = entity(index),
        response = await fetch(`${baseUrl}/views?viewId=state&entityId=${id}`, {
          signal,
        });
      assert.equal(response.status, 200);
      const snapshot = await response.json();
      verifySnapshot(
        shape,
        id,
        sequences.get(id)!,
        snapshot,
        cache?.prefix(id, sequences.get(id)!),
      );
      assert.equal(snapshot.version, latestVersions.get(id));
    }
    assert.equal(receiptCount, protocol.publications);
    assert.equal(frameCount, protocol.publications);
    assert.equal(
      dispatchDelays.length,
      protocol.publications - Math.min(active, sockets.length),
    );
    const total = [...sequences.values()].reduce((a, b) => a + b, 0);
    assert.equal(versions.size, total);
    assert.equal(Math.max(...versions), total);
    connections.check();
    const percentile = (values: number[]) =>
      [...values].sort((a, b) => a - b)[Math.ceil(values.length * 0.99) - 1];
    return {
      elapsedMs,
      guardStartEpochMs,
      guardEndEpochMs,
      cacheUsage: cache?.usage ?? null,
      startEpochMs,
      endEpochMs,
      receiptCount,
      frameCount,
      measuredBytes,
      sentBytes,
      receiptBytes,
      maxPending,
      clientCpu,
      dispatchSamples: dispatchDelays.length,
      creditToNextSendP99Ms: percentile(dispatchDelays),
      receiptP99Ms: percentile(latencies),
      deliveryP99Ms: percentile(fanouts),
      finalSnapshots: active,
      activeEntities: active,
      coldEntities: protocol.coldEntities,
      residentEntities: residentEntities(shape),
      totalPublications: total,
      sequences: Object.fromEntries(sequences),
      correctness: "passed",
    };
  } finally {
    batchAbort.abort();
    connections.close();
  }
}
