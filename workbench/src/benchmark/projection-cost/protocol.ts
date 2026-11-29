export const shapes = [
  "balanced-history",
  "hot-history",
  "balanced-latest",
] as const;
export const arms = ["original", "projected"] as const;
export type Shape = (typeof shapes)[number];
export type Arm = (typeof arms)[number];
export interface Slot {
  id: string;
  shape: Shape;
  arm: Arm;
  repetition: number;
}
export const limits = {
  processMs: 60_000,
  workMs: 27 * 60_000,
  invocationMs: 30 * 60_000,
  warmupBatches: 4,
  publications: 512,
  minimumMeasuredNanos: 1_000_000_000,
  reportBytes: 4 * 1024 * 1024,
  logBytes: 4 * 1024 * 1024,
  documentBytes: 1024 * 1024,
  retentionBytes: 128 * 1024 * 1024,
} as const;
export const batchCount = (shape: Shape) =>
  shape === "balanced-latest" ? 256 : 128;
export function schedule(): Slot[] {
  return shapes.flatMap((shape) =>
    [0, 1, 2].flatMap((repetition) =>
      [0, 1].map((offset) => {
        const arm =
          arms[(repetition + offset + (shape === "hot-history" ? 1 : 0)) % 2];
        return {
          id: `${shape}-${repetition + 1}-${arm}`,
          shape,
          arm,
          repetition: repetition + 1,
        };
      }),
    ),
  );
}
export function requireValue(
  condition: unknown,
  message: string,
): asserts condition {
  if (!condition) throw new Error(message);
}
export const integer = (value: unknown): value is number =>
  Number.isSafeInteger(value) && (value as number) >= 0;
export function sum(values: number[]): number {
  requireValue(values.every(integer), "Invalid nonnegative integer");
  const total = values.reduce((a, b) => a + BigInt(b), 0n);
  requireValue(
    total <= BigInt(Number.MAX_SAFE_INTEGER),
    "Integer total overflow",
  );
  return Number(total);
}
