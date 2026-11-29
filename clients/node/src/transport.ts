import WebSocket, { type RawData } from "ws";
import { parseReceipt, type Receipt } from "./receipt.js";
import type { PreparedPublication } from "./publication.js";

export type FailureReason =
  "network" | "timeout" | "accessRefused" | "protocolFailure";
export type AttemptResult =
  { receipt: Receipt } | { reason: FailureReason; retry: boolean };
export interface AttemptSettings {
  origin: string;
  bearer: string;
  maxReceiptBytes: number;
}
/** One socket, one send, one bounded reply. No attempt can outlive its owner. */
export function attempt(
  settings: AttemptSettings,
  publication: PreparedPublication,
  signal: AbortSignal,
  deadline: number,
  sent: () => void,
): Promise<AttemptResult> {
  return new Promise((resolve) => {
    let finished = false;
    let sending = false;
    let socket: WebSocket | undefined;
    const finish = (result: AttemptResult) => {
      if (finished) return;
      finished = true;
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
      if (socket) {
        socket.removeAllListeners();
        // terminate() while connecting may emit an asynchronous error.
        socket.on("error", () => {});
        socket.terminate();
      }
      resolve(result);
    };
    const abort = () => finish({ reason: "network", retry: false });
    const timer = setTimeout(
      () => finish({ reason: "timeout", retry: true }),
      Math.max(0, deadline - performance.now()),
    );
    signal.addEventListener("abort", abort, { once: true });
    if (signal.aborted) {
      abort();
      return;
    }
    if (performance.now() >= deadline) {
      finish({ reason: "timeout", retry: true });
      return;
    }
    try {
      socket = new WebSocket(
        settings.origin.replace(/^http:/, "ws:") + "/events",
        {
          headers: { Authorization: `Bearer ${settings.bearer}` },
          followRedirects: false,
          perMessageDeflate: false,
          maxPayload: settings.maxReceiptBytes,
        },
      );
      socket.on("unexpected-response", (_request, response) => {
        const status = response.statusCode ?? 0;
        response.destroy();
        finish(
          status === 401 || status === 403
            ? { reason: "accessRefused", retry: false }
            : status >= 500
              ? { reason: "network", retry: true }
              : { reason: "protocolFailure", retry: false },
        );
      });
      socket.on("error", (error: Error & { code?: string }) => {
        const protocol =
          error.code?.startsWith("WS_ERR_") ||
          error.code?.startsWith("HPE_") ||
          /^(Invalid (Upgrade|Sec-WebSocket)|Server (sent|indicated))/.test(
            error.message,
          );
        finish(
          protocol
            ? { reason: "protocolFailure", retry: false }
            : { reason: "network", retry: true },
        );
      });
      socket.on("close", (code) =>
        finish(
          code === 1008
            ? { reason: "accessRefused", retry: false }
            : [1002, 1003, 1007, 1009].includes(code)
              ? { reason: "protocolFailure", retry: false }
              : { reason: "network", retry: true },
        ),
      );
      socket.on("message", (data: RawData, binary: boolean) => {
        if (finished) return;
        try {
          if (!sending || binary) throw new Error("Unexpected frame");
          const bytes = Array.isArray(data)
            ? Buffer.concat(data)
            : Buffer.from(data as ArrayBuffer);
          if (bytes.length > settings.maxReceiptBytes)
            throw new Error("Oversized receipt");
          const raw = new TextDecoder("utf-8", {
            fatal: true,
            ignoreBOM: true,
          }).decode(bytes);
          const receipt = parseReceipt(
            raw,
            publication.identity,
            settings.maxReceiptBytes,
          );
          finish(
            performance.now() >= deadline
              ? { reason: "timeout", retry: true }
              : { receipt },
          );
        } catch {
          finish({ reason: "protocolFailure", retry: false });
        }
      });
      socket.on("open", () => {
        if (finished) return;
        if (performance.now() >= deadline) {
          finish({ reason: "timeout", retry: true });
          return;
        }
        if (socket!.protocol) {
          finish({ reason: "protocolFailure", retry: false });
          return;
        }
        sending = true;
        sent();
        try {
          socket!.send(publication.bytes, (error) => {
            if (error) finish({ reason: "network", retry: true });
          });
        } catch {
          finish({ reason: "network", retry: true });
        }
      });
    } catch {
      finish({ reason: "network", retry: false });
    }
  });
}
