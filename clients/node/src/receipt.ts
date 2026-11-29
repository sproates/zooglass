import { parseJson, type Json } from "./lossless.js";
import {
  identifier,
  integerToken,
  keys,
  object,
  type PublicationIdentity,
} from "./publication.js";

export interface FieldOutcome {
  readonly field: string;
  readonly status: "accepted" | "rejected";
  readonly reason: string | null;
  readonly changed: boolean;
}
export interface TargetOutcome {
  readonly viewId: string;
  readonly entityId: string | null;
  readonly status: "accepted" | "rejected";
  readonly reason: string | null;
  readonly changedFields: readonly string[];
  readonly fields: readonly FieldOutcome[] | null;
}
export interface Receipt {
  readonly raw: string;
  readonly status:
    "applied" | "committed" | "duplicate" | "rejected" | "failed";
  readonly reason: string;
  readonly stream: Omit<PublicationIdentity, "publicationSequence">;
  readonly publicationSequence: number;
  readonly version: string | null;
  readonly changedViews: readonly string[];
  readonly targets: readonly TargetOutcome[] | null;
  readonly durable: boolean;
}
const pairs: Record<string, readonly string[]> = {
  applied: ["memory"],
  committed: ["sqlite"],
  duplicate: ["alreadyApplied", "alreadyCommitted"],
  rejected: [
    "unknownSource",
    "unknownEpoch",
    "streamLimit",
    "outsideRetention",
    "identityConflict",
    "beforeProgressStart",
    "progressLimit",
    "pendingViewLimit",
    "historyLimit",
  ],
  failed: ["processingFailure"],
};
function strings(value: Json | undefined): readonly string[] {
  if (!Array.isArray(value)) throw new Error("Expected identifier list");
  const result = value.map(identifier);
  if (new Set(result).size !== result.length)
    throw new Error("Duplicate identifiers");
  return Object.freeze(result);
}
function reason(value: Json | undefined, status: string): string | null {
  if (status === "accepted" && value === null) return null;
  if (
    status === "rejected" &&
    (value === "behindWatermark" || value === "factMetadataRequired")
  )
    return value;
  throw new Error("Unknown target or field outcome");
}
function target(value: Json, legacy: boolean): TargetOutcome {
  const t = object(value);
  keys(
    t,
    ["viewId", "entityId", "status", "reason", "changedFields"],
    ["fields"],
  );
  const viewId = identifier(t.viewId);
  const entityId = t.entityId === null ? null : identifier(t.entityId);
  const changedFields = strings(t.changedFields);
  if (t.status !== "accepted" && t.status !== "rejected")
    throw new Error("Unknown target status");
  if (entityId === null) {
    if (
      t.status !== "rejected" ||
      t.reason !== "unknownEntityMapping" ||
      changedFields.length
    )
      throw new Error("Invalid unmapped target");
  } else reason(t.reason, t.status);
  let fields: readonly FieldOutcome[] | null = null;
  if (t.fields == null) {
    if (!legacy || (entityId !== null && t.status !== "accepted"))
      throw new Error("Missing field outcomes");
  } else {
    if (!Array.isArray(t.fields)) throw new Error("Invalid field outcomes");
    fields = Object.freeze(
      t.fields.map((v) => {
        const f = object(v);
        keys(f, ["field", "status", "reason", "changed"]);
        if (
          (f.status !== "accepted" && f.status !== "rejected") ||
          typeof f.changed !== "boolean"
        )
          throw new Error("Invalid field outcome");
        return Object.freeze({
          field: identifier(f.field),
          status: f.status,
          reason: reason(f.reason, f.status),
          changed: f.changed,
        });
      }),
    );
    if (new Set(fields.map((f) => f.field)).size !== fields.length)
      throw new Error("Duplicate field outcomes");
    if (entityId === null ? fields.length !== 0 : fields.length === 0)
      throw new Error("Invalid target fields");
    const changedNames = new Set(changedFields);
    if (fields.some((f) => f.changed !== changedNames.has(f.field)))
      throw new Error("Inconsistent changed field");
    if (entityId !== null) {
      if (
        changedFields.length &&
        !fields.some((f) => f.status === "accepted" && f.changed)
      )
        throw new Error("Invalid changed target");
      const accepted = fields.some((f) => f.status === "accepted");
      if (
        accepted !== (t.status === "accepted") ||
        (!accepted && fields[0].reason !== t.reason)
      )
        throw new Error("Inconsistent target status");
    }
  }
  return Object.freeze({
    viewId,
    entityId,
    status: t.status,
    reason: t.reason as string | null,
    changedFields,
    fields,
  });
}
export function parseReceipt(
  raw: string,
  identity: PublicationIdentity,
  maxBytes: number,
): Receipt {
  if (Buffer.byteLength(raw) > maxBytes)
    throw new Error("Receipt byte limit exceeded");
  const value = object(parseJson(raw, maxBytes));
  keys(
    value,
    [
      "status",
      "reason",
      "stream",
      "publicationSequence",
      "version",
      "changedViews",
    ],
    ["targets"],
  );
  const status = value.status;
  if (
    typeof status !== "string" ||
    !Object.hasOwn(pairs, status) ||
    typeof value.reason !== "string" ||
    !pairs[status].includes(value.reason)
  )
    throw new Error("Unknown publication outcome");
  const stream = object(value.stream);
  keys(stream, ["sourceId", "epoch", "sourceEntityId"]);
  const correlated = Object.freeze({
    sourceId: identifier(stream.sourceId),
    epoch: identifier(stream.epoch),
    sourceEntityId: identifier(stream.sourceEntityId),
  });
  const publicationSequence = Number(
    integerToken(raw, "publicationSequence", 9007199254740991n, 1n),
  );
  if (
    correlated.sourceId !== identity.sourceId ||
    correlated.epoch !== identity.epoch ||
    correlated.sourceEntityId !== identity.sourceEntityId ||
    publicationSequence !== identity.publicationSequence
  )
    throw new Error("Receipt identity mismatch");
  const version =
    value.version === null
      ? null
      : integerToken(
          raw,
          "version",
          9223372036854775807n,
          status === "rejected" ? 0n : 1n,
        );
  if ((status === "failed") !== (version === null))
    throw new Error("Invalid receipt version");
  const changedViews = strings(value.changedViews);
  let targets: readonly TargetOutcome[] | null;
  if (value.targets == null) {
    if (status !== "duplicate") throw new Error("Missing target evidence");
    targets = null;
  } else {
    if (!Array.isArray(value.targets)) throw new Error("Invalid targets");
    targets = Object.freeze(
      value.targets.map((t) => target(t, status === "duplicate")),
    );
    if (new Set(targets.map((t) => t.viewId)).size !== targets.length)
      throw new Error("Duplicate target outcomes");
  }
  if (
    (status === "duplicate" || status === "failed" || status === "rejected") &&
    changedViews.length
  )
    throw new Error("Invalid changed views for outcome");
  if ((status === "failed" || status === "rejected") && targets?.length)
    throw new Error("Invalid rejection targets");
  return Object.freeze({
    raw,
    status: status as Receipt["status"],
    reason: value.reason,
    stream: correlated,
    publicationSequence,
    version,
    changedViews,
    targets,
    durable:
      status === "committed" ||
      (status === "duplicate" && value.reason === "alreadyCommitted"),
  });
}
export interface RequiredTarget {
  readonly viewId: string;
  readonly entityId: string;
  readonly field: string;
}
export interface TargetAssessment {
  readonly status: "passed" | "failed" | "unknown";
  readonly outcomes: readonly {
    readonly required: RequiredTarget;
    readonly status: "passed" | "failed" | "unknown";
    readonly reason: string | null;
  }[];
}
export function assessRequiredTargets(
  receipt: Receipt,
  required: readonly RequiredTarget[],
): TargetAssessment {
  if (!Array.isArray(required) || !required.length)
    throw new Error("Specify at least one required target field");
  const outcomes = required.map((r) => {
    const wanted = Object.freeze({
      viewId: identifier(r.viewId),
      entityId: identifier(r.entityId),
      field: identifier(r.field),
    });
    const t = receipt.targets?.find(
      (t) =>
        t.viewId === wanted.viewId &&
        (t.entityId === wanted.entityId || t.entityId === null),
    );
    const f = t?.fields?.find((f) => f.field === wanted.field);
    const status =
      t?.status === "rejected" || f?.status === "rejected"
        ? "failed"
        : f?.status === "accepted"
          ? "passed"
          : "unknown";
    return Object.freeze({
      required: wanted,
      status,
      reason: f?.reason ?? t?.reason ?? null,
    });
  });
  const status = outcomes.some((o) => o.status === "failed")
    ? "failed"
    : outcomes.some((o) => o.status === "unknown")
      ? "unknown"
      : "passed";
  return Object.freeze({ status, outcomes: Object.freeze(outcomes) });
}
