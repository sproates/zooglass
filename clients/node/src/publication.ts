import { Decimal, parseJson, type Json } from "./lossless.js";

export interface PublicationIdentity {
  readonly sourceId: string;
  readonly epoch: string;
  readonly sourceEntityId: string;
  readonly publicationSequence: number;
}
export interface PreparedPublication {
  readonly bytes: string;
  readonly identity: PublicationIdentity;
}
export interface PreparationLimits {
  readonly maxPublicationBytes?: number;
}
const prepared = new WeakMap<object, number>();
export const defaultPublicationBytes = 64 * 1024;

export function byteLimit(value: number): number {
  if (!Number.isSafeInteger(value) || value < 1 || value > 16 * 1024 * 1024)
    throw new Error("Byte limit must be an integer from 1 to 16777216");
  return value;
}
export function object(value: Json | undefined): Record<string, Json> {
  if (
    !value ||
    typeof value !== "object" ||
    Array.isArray(value) ||
    value instanceof Decimal
  )
    throw new Error("Expected a JSON object");
  return value;
}
export function keys(
  value: Record<string, Json>,
  required: string[],
  optional: string[] = [],
) {
  if (
    required.some((k) => !Object.hasOwn(value, k)) ||
    Object.keys(value).some(
      (k) => !required.includes(k) && !optional.includes(k),
    )
  )
    throw new Error("Unexpected JSON fields");
}
/** Match Java String.isBlank without trimming or normalising protocol identities. */
export function identifier(value: Json | undefined): string {
  if (
    typeof value !== "string" ||
    // Java intentionally counts these control characters as whitespace.
    // eslint-disable-next-line no-control-regex
    !/[^\u0009-\u000d\u001c-\u0020\u1680\u2000-\u2006\u2008-\u200a\u2028\u2029\u205f\u3000]/u.test(
      value,
    )
  )
    throw new Error("Expected a nonblank identifier");
  return value;
}
/** Input has already passed bounded JSON validation. Inspect spelling, not numeric value. */
export function topLevelToken(
  bytes: string,
  field: string,
): string | undefined {
  const tokens = bytes.matchAll(
    /"(?:\\.|[^"\\])*"|[{}[\]:,]|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null/g,
  );
  let depth = 0;
  let previous = "";
  let wanted = false;
  for (const [token] of tokens) {
    if (wanted) return token;
    if (token === "{" || token === "[") depth++;
    else if (token === "}" || token === "]") depth--;
    else if (depth === 1 && token === ":" && previous.startsWith('"'))
      wanted = JSON.parse(previous) === field;
    previous = token;
  }
}
export function integerToken(
  bytes: string,
  field: string,
  maximum: bigint,
  minimum = 0n,
): string {
  const token = topLevelToken(bytes, field);
  if (
    !token ||
    !/^(0|[1-9]\d*)$/.test(token) ||
    BigInt(token) < minimum ||
    BigInt(token) > maximum
  )
    throw new Error("Invalid integral protocol number");
  return token;
}
export function preparePublication(
  bytes: string,
  limits: PreparationLimits = {},
): PreparedPublication {
  if (typeof bytes !== "string")
    throw new Error("Publication must be original JSON text");
  const max = byteLimit(limits.maxPublicationBytes ?? defaultPublicationBytes);
  if (Buffer.byteLength(bytes) > max)
    throw new Error("Publication byte limit exceeded");
  const value = object(parseJson(bytes, max));
  keys(value, [
    "sourceId",
    "epoch",
    "sourceEntityId",
    "publicationSequence",
    "type",
    "payload",
  ]);
  identifier(value.type);
  object(value.payload);
  const identity = Object.freeze({
    sourceId: identifier(value.sourceId),
    epoch: identifier(value.epoch),
    sourceEntityId: identifier(value.sourceEntityId),
    publicationSequence: Number(
      integerToken(bytes, "publicationSequence", 9007199254740991n, 1n),
    ),
  });
  const publication = Object.freeze({ bytes, identity });
  prepared.set(publication, max);
  return publication;
}
export function validatePrepared(
  publication: PreparedPublication,
  limit: number,
) {
  if (!publication || !prepared.has(publication))
    throw new Error("Use preparePublication before delivery");
  if (limit < prepared.get(publication)!)
    preparePublication(publication.bytes, { maxPublicationBytes: limit });
}
