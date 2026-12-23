import {
  Decimal,
  JsonSizeError,
  jsonLimits,
  parseJson,
  utf8Bytes,
  type Json,
} from "../../node/src/lossless.js";

export type Payload =
  | null
  | boolean
  | string
  | Decimal
  | readonly Payload[]
  | { readonly [key: string]: Payload | undefined };
export type Resource = Readonly<{ viewId: string; entityId: string }>;

export function toSafeInteger(value: Decimal): number {
  const result = Number(value.text);
  if (value.text.includes(".") || !Number.isSafeInteger(result)) {
    throw new RangeError("Expected a safe integer");
  }
  return result;
}

export function approximate(value: Decimal): number {
  const result = Number(value.text);
  if (!Number.isFinite(result)) {
    throw new RangeError("Outside finite display range");
  }
  return result;
}

function invalid(): never {
  throw new Error("Invalid viewer message");
}

type Dictionary<T> = { readonly [key: string]: T | undefined };

function object(value: Json): Record<string, Json> {
  if (
    !value ||
    typeof value !== "object" ||
    Array.isArray(value) ||
    value instanceof Decimal
  ) {
    return invalid();
  }
  return value;
}

function dictionary<T>(value: Json, read: (item: Json) => T): Dictionary<T> {
  const result = Object.create(null);
  for (const [key, item] of Object.entries(object(value))) {
    result[key] = read(item);
  }
  return result;
}

function list<T>(value: Json, read: (item: Json) => T): readonly T[] {
  return Array.isArray(value) ? value.map((item) => read(item)) : invalid();
}

function nullable<T>(value: Json, read: (item: Json) => T) {
  return value === null ? null : read(value);
}

function text(value: Json) {
  return typeof value === "string" && value.trim() ? value : invalid();
}

function choice<T extends string>(value: Json, ...options: T[]): T {
  return options.find((option) => option === value) ?? invalid();
}

function integer(value: Json, min = 0n, max = 9223372036854775807n) {
  if (
    !(value instanceof Decimal) ||
    value.text.includes(".") ||
    value.text.length > 19
  ) {
    return invalid();
  }
  const number = BigInt(value.text);
  return number >= min && number <= max ? number : invalid();
}

const sequence = (value: Json) => integer(value, 1n, 9007199254740991n);
const observed = (value: Json) => integer(value, 0n, 9007199254740991n);

function facts(value: Json) {
  const f = object(value);
  return {
    minimumBirthSequence: sequence(f.minimumBirthSequence),
    retainedCount: integer(f.retainedCount),
    activeCount: integer(f.activeCount),
  } as const;
}

function field(value: Json) {
  const f = object(value);
  return {
    freshness: choice(
      f.freshness,
      "absent",
      "unspecified",
      "fresh",
      "stale",
      "ageUnknown",
    ),
    receivedAtMillis: nullable(f.receivedAtMillis, integer),
    inputs: list(f.inputs, text),
    ...(Object.hasOwn(f, "facts") ? { facts: facts(f.facts) } : {}),
  } as const;
}

function input(value: Json) {
  const i = object(value);
  if (typeof i.sourceContractViolated !== "boolean") {
    return invalid();
  }
  return {
    state: choice(i.state, "unmapped", "notObserved", "observed"),
    mode: choice(i.mode, "untracked", "contiguousSequence"),
    epoch: text(i.epoch),
    sourceEntityId: nullable(i.sourceEntityId, text),
    startSequence: nullable(i.startSequence, sequence),
    observedThrough: nullable(i.observedThrough, observed),
    watermarkThrough: nullable(i.watermarkThrough, sequence),
    completeThrough: nullable(i.completeThrough, sequence),
    completeness: choice(
      i.completeness,
      "unknown",
      "completeThrough",
      "incomplete",
      "violated",
    ),
    admissionFloor: nullable(i.admissionFloor, sequence),
    sourceContractViolated: i.sourceContractViolated,
    missingRanges: list(i.missingRanges, (item) => {
      const range = object(item);
      return {
        from: sequence(range.from),
        through: sequence(range.through),
        status: choice(range.status, "provisional", "confirmed", "expired"),
      } as const;
    }),
  } as const;
}

function snapshot(message: Record<string, Json>, ids: Resource) {
  const status = object(message.status);
  return {
    type: "view-update",
    ...ids,
    version: integer(message.version),
    data: object(message.data) as Dictionary<Payload>,
    provenance: dictionary(message.provenance, (item) => {
      const p = object(item);
      return {
        sourceId: text(p.sourceId),
        epoch: text(p.epoch),
        sourceEntityId: text(p.sourceEntityId),
      } as const;
    }),
    publicationSequences: dictionary(message.publicationSequences, (item) =>
      list(item, sequence),
    ),
    status: {
      publication: choice(status.publication, "ready", "partial", "waiting"),
      missingFields: list(status.missingFields, text),
      missingRequiredFields: list(status.missingRequiredFields, text),
      fields: dictionary(status.fields, field),
      inputs: dictionary(status.inputs, input),
    },
  } as const;
}

export type Snapshot = ReturnType<typeof snapshot>;

function freeze(value: unknown) {
  if (value !== null && typeof value === "object") {
    for (const child of Object.values(value)) {
      freeze(child);
    }
    Object.freeze(value);
  }
}

const messageLimit = 1024 * 1024;
type Message =
  | {
      issue:
        "accessDenied" | "accessUnavailable" | "request" | "size" | "protocol";
    }
  | { ack: Resource }
  | { update: Snapshot; bytes: number };

export function decode(raw: unknown): Message {
  if (typeof raw !== "string") {
    return { issue: "protocol" };
  }
  if (raw.length > messageLimit) {
    return { issue: "size" };
  }
  const bytes = utf8Bytes(raw);
  if (bytes > messageLimit) {
    return { issue: "size" };
  }
  try {
    const message = object(parseJson(raw, messageLimit, jsonLimits.digits));
    if (message.type === "error") {
      if (
        message.code === "accessDenied" ||
        message.code === "accessUnavailable"
      ) {
        return { issue: message.code };
      }
      return {
        issue: typeof message.message === "string" ? "request" : "protocol",
      };
    }
    const ids = {
      viewId: text(message.viewId),
      entityId: text(message.entityId),
    };
    if (message.type === "subscribed" && message.recovery === "freshSnapshot") {
      return { ack: ids };
    }
    if (message.type !== "view-update") {
      return { issue: "protocol" };
    }
    const update = snapshot(message, ids);
    freeze(update);
    return { update, bytes };
  } catch (error) {
    return { issue: error instanceof JsonSizeError ? "size" : "protocol" };
  }
}
