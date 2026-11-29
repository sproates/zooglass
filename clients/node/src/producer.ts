import { setTimeout as delay } from "node:timers/promises";
import {
  byteLimit,
  defaultPublicationBytes,
  validatePrepared,
  type PreparedPublication,
} from "./publication.js";
import { attempt, type FailureReason } from "./transport.js";
import type { Receipt } from "./receipt.js";

export interface ProducerSettings {
  readonly origin: string;
  readonly bearer: string;
  readonly maxPublicationBytes?: number;
  readonly maxReceiptBytes?: number;
  readonly maxAttempts?: number;
  readonly stepTimeoutMs?: number;
  readonly episodeTimeoutMs?: number;
}
export type DeliveryResult =
  | {
      readonly kind: "receipt";
      readonly receipt: Receipt;
      readonly attempts: number;
    }
  | {
      readonly kind: "unresolved";
      readonly publication: PreparedPublication;
      readonly reason:
        FailureReason | "aborted" | "closed" | "deadline" | "processingFailure";
      readonly attempts: number;
      readonly mayHaveSent: boolean;
      readonly lastProcessingFailure?: Receipt;
    };
export interface Producer {
  deliver(
    publication: PreparedPublication,
    signal?: AbortSignal,
  ): Promise<DeliveryResult>;
  close(): void;
}
function bounded(value: number, max: number): number {
  if (!Number.isSafeInteger(value) || value < 1 || value > max)
    throw new Error(`Expected an integer from 1 to ${max}`);
  return value;
}
function settings(settings: ProducerSettings) {
  const input = {
    origin: settings.origin,
    bearer: settings.bearer,
    maxPublicationBytes: settings.maxPublicationBytes,
    maxReceiptBytes: settings.maxReceiptBytes,
    maxAttempts: settings.maxAttempts,
    stepTimeoutMs: settings.stepTimeoutMs,
    episodeTimeoutMs: settings.episodeTimeoutMs,
  };
  if (
    typeof input.origin !== "string" ||
    !/^http:\/\/127\.0\.0\.1:([1-9]\d{0,4})$/.test(input.origin) ||
    Number(input.origin.split(":").at(-1)) > 65535
  )
    throw new Error(
      "Configure http://127.0.0.1 with an explicit port and no path",
    );
  if (
    typeof input.bearer !== "string" ||
    input.bearer.length < 32 ||
    input.bearer.length > 4096 ||
    !/^[A-Za-z0-9._~+/-]+=*$/.test(input.bearer)
  )
    throw new Error("Configure a bounded bearer credential without whitespace");
  return Object.freeze({
    origin: input.origin,
    bearer: input.bearer,
    maxPublicationBytes: byteLimit(
      input.maxPublicationBytes ?? defaultPublicationBytes,
    ),
    maxReceiptBytes: byteLimit(input.maxReceiptBytes ?? 1024 * 1024),
    maxAttempts: bounded(input.maxAttempts ?? 3, 3),
    stepTimeoutMs: bounded(input.stepTimeoutMs ?? 5000, 5000),
    episodeTimeoutMs: bounded(input.episodeTimeoutMs ?? 30000, 30000),
  });
}
export function createProducer(input: ProducerSettings): Producer {
  const config = settings(input);
  const lifetime = new AbortController();
  let active = false;
  return Object.freeze({
    close() {
      lifetime.abort();
    },
    async deliver(
      publication: PreparedPublication,
      signal?: AbortSignal,
    ): Promise<DeliveryResult> {
      if (active)
        throw new Error("A producer permits only one active delivery");
      validatePrepared(publication, config.maxPublicationBytes);
      const cancelled = signal
        ? AbortSignal.any([signal, lifetime.signal])
        : lifetime.signal;
      active = true;
      let attempts = 0;
      let mayHaveSent = false;
      let lastProcessingFailure: Receipt | undefined;
      let reason: Extract<DeliveryResult, { kind: "unresolved" }>["reason"] =
        "network";
      const unresolved = (): DeliveryResult =>
        Object.freeze({
          kind: "unresolved",
          publication,
          attempts,
          mayHaveSent,
          reason: lifetime.signal.aborted
            ? "closed"
            : cancelled.aborted
              ? "aborted"
              : reason,
          ...(lastProcessingFailure ? { lastProcessingFailure } : {}),
        });
      const deadline = performance.now() + config.episodeTimeoutMs;
      try {
        while (attempts < config.maxAttempts) {
          if (cancelled.aborted) return unresolved();
          let remaining = deadline - performance.now();
          if (remaining <= 0) {
            reason = "deadline";
            return unresolved();
          }
          if (attempts) {
            const wait = attempts * 250;
            const retryCannotFit = wait >= remaining;
            try {
              await delay(Math.min(wait, remaining), undefined, {
                signal: cancelled,
              });
            } catch {
              return unresolved();
            }
            remaining = deadline - performance.now();
            if (retryCannotFit || remaining <= 0) {
              reason = "deadline";
              return unresolved();
            }
          }
          attempts++;
          const result = await attempt(
            config,
            publication,
            cancelled,
            Math.min(deadline, performance.now() + config.stepTimeoutMs),
            () => {
              mayHaveSent = true;
            },
          );
          if ("receipt" in result) {
            if (result.receipt.status !== "failed")
              return Object.freeze({
                kind: "receipt",
                receipt: result.receipt,
                attempts,
              });
            lastProcessingFailure = result.receipt;
            reason = "processingFailure";
          } else {
            reason = result.reason;
            if (!result.retry) return unresolved();
          }
        }
        if (performance.now() >= deadline) reason = "deadline";
        return unresolved();
      } finally {
        active = false;
      }
    },
  });
}
