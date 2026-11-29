import assert from "node:assert/strict";
import type { RuntimeConfiguration } from "../../service/runtime-contract.js";

export const shapes = [
  "balanced-history",
  "hot-history",
  "balanced-latest",
] as const;
export type Shape = (typeof shapes)[number];
export const protocol = {
  sourceSockets: 4,
  coldEntities: 84,
  balancedEntities: 16,
  seedPerActive: 32,
  warmup: 32,
  publications: 512,
  payloadBytes: 256,
  maxHistoryEntries: 1000,
  outstandingPerSocket: 1,
  deadlineMs: 120000,
  heap: ["-Xms512m", "-Xmx512m"],
};
export const entity = (i: number) => `entity-${i}`;
export const source = (id: string) => ({
  sourceId: "multicore",
  epoch: "run",
  sourceEntityId: id,
});
export function payload(id: string, sequence: number) {
  const value = { marker: `${id}:${sequence}`, padding: "" };
  value.padding = "x".repeat(
    protocol.payloadBytes - Buffer.byteLength(JSON.stringify(value)),
  );
  return value;
}
export function activeEntities(shape: Shape) {
  return shape === "hot-history" ? 1 : protocol.balancedEntities;
}
export function residentEntities(shape: Shape) {
  return activeEntities(shape) + protocol.coldEntities;
}
export function configuration(shape: Shape): RuntimeConfiguration {
  assert(shapes.includes(shape));
  return {
    contractVersion: 2,
    storage: "memory",
    maxStreams: 1000,
    identityWindow: 64,
    maxHistoryEntries: protocol.maxHistoryEntries,
    sources: [{ id: "multicore", epoch: "run" }],
    views: [
      {
        id: "state",
        fields: {
          value: {
            sourceId: "multicore",
            type: "value",
            mode:
              shape === "balanced-latest"
                ? "latestBySequence"
                : "historyBySequence",
          },
        },
      },
    ],
  };
}
export function expectedValue(shape: Shape, id: string, sequence: number) {
  return shape === "balanced-latest"
    ? payload(id, sequence)
    : Array.from({ length: sequence }, (_, i) => payload(id, i + 1));
}
export function verifySnapshot(
  shape: Shape,
  id: string,
  sequence: number,
  raw: unknown,
  expected?: { values: unknown; sequences: readonly number[] },
) {
  const value = raw as {
    viewId: string;
    entityId: string;
    version: number;
    data: unknown;
    provenance: unknown;
    publicationSequences: unknown;
    status: {
      publication: string;
      missingFields: string[];
      missingRequiredFields: string[];
      inputs: { multicore: { state: string } };
    };
  };
  assert.equal(value.viewId, "state");
  assert.equal(value.entityId, id);
  assert(Number.isSafeInteger(value.version) && value.version > 0);
  assert.deepEqual(value.data, {
    value: expected ? expected.values : expectedValue(shape, id, sequence),
  });
  assert.deepEqual(value.provenance, { value: source(id) });
  assert.deepEqual(value.publicationSequences, {
    value: expected
      ? expected.sequences
      : shape === "balanced-latest"
        ? [sequence]
        : Array.from({ length: sequence }, (_, i) => i + 1),
  });
  assert.deepEqual(value.status, {
    publication: "ready",
    missingFields: [],
    missingRequiredFields: [],
    fields: {
      value: {
        freshness: "unspecified",
        receivedAtMillis: null,
        inputs: ["multicore"],
      },
    },
    inputs: {
      multicore: {
        state: "observed",
        mode: "untracked",
        epoch: "run",
        sourceEntityId: id,
        startSequence: null,
        observedThrough: null,
        watermarkThrough: null,
        completeThrough: null,
        completeness: "unknown",
        admissionFloor: Math.max(1, sequence - 63),
        sourceContractViolated: false,
        missingRanges: [],
      },
    },
  });
}
