export const defaults = Object.freeze({
  maxCommands: 128,
  maxOrders: 128,
  maxRetainedBytes: 16 * 1024 * 1024,
  maxPublicationBytes: 65536,
  maxReceiptBytes: 65536,
  maxAttempts: 3,
  stepTimeoutMs: 5000,
  episodeTimeoutMs: 30000,
});
export function id(value) {
  if (
    typeof value !== "string" ||
    !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(value)
  )
    throw new Error("Expected a bounded application identifier");
  return value;
}
export function configuration(input) {
  const names = [
    "origin",
    "sourceId",
    "epoch",
    "viewId",
    "field",
    "continuity",
    ...Object.keys(defaults),
  ];
  if (
    !input ||
    typeof input !== "object" ||
    Array.isArray(input) ||
    Object.keys(input).some((k) => !names.includes(k))
  )
    throw new Error("Unknown example configuration");
  const result = {
    origin: input.origin,
    sourceId: id(input.sourceId),
    epoch: id(input.epoch),
    viewId: id(input.viewId),
    field: id(input.field),
    continuity: id(input.continuity),
  };
  if (
    !/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(result.origin) ||
    Number(result.origin.split(":").at(-1)) > 65535
  )
    throw new Error("Expected local operator origin");
  for (const [key, limit] of Object.entries(defaults)) {
    const value = input[key] ?? limit;
    if (!Number.isSafeInteger(value) || value < 1 || value > limit)
      throw new Error(`Invalid ${key}`);
    result[key] = value;
  }
  return Object.freeze(result);
}
export function command(input) {
  if (
    !input ||
    typeof input !== "object" ||
    Array.isArray(input) ||
    Object.keys(input).sort().join(",") !== "commandId,orderId,status"
  )
    throw new Error("Invalid order command");
  if (!["placed", "paid", "shipped", "cancelled"].includes(input.status))
    throw new Error("Unknown order status");
  return Object.freeze({
    commandId: id(input.commandId),
    orderId: id(input.orderId),
    status: input.status,
  });
}
