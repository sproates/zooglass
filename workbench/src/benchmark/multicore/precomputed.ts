import assert from "node:assert/strict";
import {
  activeEntities,
  entity,
  payload,
  protocol,
  residentEntities,
  type Shape,
} from "./workload.js";

export const cacheLimits = {
  encodedBytes: 64 * 1024 * 1024,
  payloads: 4096,
  arrays: 4096,
  references: 131072,
};
interface Value {
  readonly marker: string;
  readonly padding: string;
}
interface Prefix {
  readonly values: readonly Value[];
  readonly sequences: readonly number[];
}
/** Authored once before any I/O. No returned frame can contribute an expected value. */
export class Precomputed {
  readonly usage = { encodedBytes: 0, payloads: 0, arrays: 0, references: 0 };
  private readonly prefixes = new Map<string, readonly Prefix[]>();
  constructor(
    readonly shape: Shape,
    readonly limits = cacheLimits,
  ) {
    assert.equal(
      shape,
      "balanced-history",
      "The correction admits only balanced history",
    );
    for (let i = 0; i < residentEntities(shape); i++) {
      const id = entity(i);
      const active: boolean = i < activeEntities(shape);
      const count: number = active
        ? protocol.seedPerActive +
          (protocol.warmup + protocol.publications) / activeEntities(shape)
        : 1;
      assert(Number.isInteger(count));
      const values: Value[] = [];
      const rows: Prefix[] = [];
      for (let sequence = 1; sequence <= count; sequence++) {
        values.push(Object.freeze(payload(id, sequence)));
        this.usage.payloads++;
        const prefix = Object.freeze({
          values: Object.freeze([...values]),
          sequences: Object.freeze(
            Array.from({ length: sequence }, (_, n) => n + 1),
          ),
        });
        this.usage.arrays += 2;
        this.usage.references += sequence * 2;
        rows.push(prefix);
        this.check();
      }
      this.usage.arrays++;
      this.usage.references += rows.length;
      this.check();
      this.prefixes.set(id, Object.freeze(rows));
    }
    Object.freeze(this.usage);
  }
  private check() {
    for (const key of Object.keys(
      cacheLimits,
    ) as (keyof typeof cacheLimits)[]) {
      if (this.usage[key] > this.limits[key])
        throw new Error(`Precomputed ${key} limit exceeded`);
    }
  }
  prefix(id: string, sequence: number) {
    assert(Number.isSafeInteger(sequence) && sequence > 0);
    const prefix = this.prefixes.get(id)?.[sequence - 1];
    assert(prefix, "Publication outside frozen fixture");
    return prefix;
  }
  value(id: string, sequence: number) {
    return this.prefix(id, sequence).values[sequence - 1];
  }
}
