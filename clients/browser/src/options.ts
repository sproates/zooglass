import { utf8Bytes } from "../../node/src/lossless.js";
import type { Resource } from "./protocol.js";

export interface ViewerOptions {
  readonly access: "open";
  readonly resources: readonly Resource[];
  readonly endpoint?: string;
  readonly retainOnDisconnect?: false;
}

export function matches(a: Resource, b: Resource) {
  return a.viewId === b.viewId && a.entityId === b.entityId;
}

function id(value: string) {
  if (
    typeof value !== "string" ||
    !value.trim() ||
    value.length > 1024 ||
    /[\uD800-\uDFFF]/u.test(value) ||
    utf8Bytes(value) > 1024
  ) {
    throw new TypeError("Expected a nonblank Unicode ID up to 1 KiB");
  }
  return value;
}

function viewerUrl(endpoint?: string) {
  const secure = location.protocol === "https:";
  if (endpoint === undefined) {
    if (!secure && location.protocol !== "http:") {
      throw new TypeError("Expected an HTTP or HTTPS page");
    }
    return (secure ? "wss://" : "ws://") + location.host + "/views/live";
  }
  if (
    typeof endpoint !== "string" ||
    !/^wss?:\/\//i.test(endpoint) ||
    /[?#]/.test(endpoint) ||
    !URL.canParse(endpoint)
  ) {
    throw new TypeError("Expected a trusted WebSocket URL");
  }
  const url = new URL(endpoint);
  if (url.username || url.password || (secure && url.protocol !== "wss:")) {
    throw new TypeError("Unsafe viewer URL");
  }
  return url.href;
}

export function validate({
  access,
  resources,
  endpoint,
  retainOnDisconnect = false,
}: ViewerOptions) {
  if (access !== "open" || retainOnDisconnect !== false) {
    throw new TypeError("Only open viewers without retention are supported");
  }
  if (
    !Array.isArray(resources) ||
    resources.length < 1 ||
    resources.length > 32
  ) {
    throw new TypeError("Expected 1 to 32 resources");
  }
  const pairs: Resource[] = [];
  for (const { viewId, entityId } of resources) {
    const pair = Object.freeze({ viewId: id(viewId), entityId: id(entityId) });
    if (pairs.some((existing) => matches(existing, pair))) {
      throw new TypeError("Duplicate resource");
    }
    pairs.push(pair);
  }
  return { pairs: Object.freeze(pairs), url: viewerUrl(endpoint) };
}
