# Browser host and run lifetimes

The application host can now outlive a browser launcher and a ZooGlass run.
The default CLI uses owned-browser mode: Reset replaces the service, host and
page. [External fleet mode](external-viewers.md) uses the same run/data-route
primitives with separate viewer leases; Reset retains the registered pages.

## Ownership

`startApplicationHost({ application, onControl })` owns the loopback HTTP server,
asset allowlist and registered control connection. It does not launch Chromium
or ZooGlass. Its `replaceRun(baseUrl)` method retires the previous run and returns
a new immutable run binding with its own ID, data route, executor, observations
and cancellation signal. Keep that binding with the scenario it belongs to;
do not look up a new executor on behalf of old work.

`launchOwnedBrowser(pageUrl, options)` owns only Chromium and its page. Closing
it leaves a caller-owned host running. `startBrowserSession` composes the host,
run and launcher for existing scripted verification, with the same cleanup and
failed-page inspection behaviour as before. Applications still supply their own
assets, client identity and presentation; none of the shared modules imports a demo.

```mermaid
flowchart TB
  owner["Caller / demo composition"]
  host["Stable application host<br/>HTTP assets and control socket"]
  browser["Optional owned browser<br/>Chromium process and page"]
  run["Replaceable run binding<br/>identity, executor and receipts"]
  route["Run data route and fault gate"]
  service["ZooGlass service for this run"]
  owner -->|owns| host
  owner -->|may launch separately| browser
  owner -->|starts and closes| service
  browser -->|loads page and registers once| host
  host -->|replaces| run
  run -->|owns and retires| route
  route -->|proxies data| service
```

## Replacement handshake

The caller stops scenario dispatch before replacement. It prepares the next
service, calls `replaceRun`, then awaits `run.waitForReady(signal)` before opening
the next scenario session or sending actions. Readiness has a default 15-second
bound; interruption or timeout fails that run, not the stable host.

Replacement closes old data connections, including pending upstream handshakes,
and cancels the old executor. The registered control socket receives `run-changed`
with the new identity and data path. The browser closes its previous application
client, clears its command cache and presentation, creates a new client, and
acknowledges readiness with the new run ID. Its document and URL stay in place.
The new data path rejects upgrades until that acknowledgement arrives.

The fleet app releases map listeners and tile timers, clears rows, selection,
history and activity, and starts waiting for received data. Its new map has no
markers until actual snapshots arrive. The single-vehicle renderer also clears
its retained state. These are application presentation responsibilities; the
shared bridge only knows the client factory and lifecycle hooks.

Old route URLs cannot reach the replacement service. Old acknowledgements,
receipts and controls cannot affect the new run. An asynchronous command or
receipt callback from the previous browser client retains its old binding and
is discarded after replacement. A closed control connection still fails the
single required client in owned verification mode. External-session leases and
observer policies are described in the [external-viewer guide](external-viewers.md).

## Evidence and limits

- `test/browser/host-lifetime.test.ts` runs the fleet fixture against three fresh
  ZooGlass processes using one host, page and control socket. It checks cleared
  UI/receipt state, fresh snapshots, established-route retirement, old-route
  refusal, readiness gating and timeout, and launcher/host cleanup separation.
- `test/browser/bridge-replacement.test.ts` uses a deliberately delayed client to
  prove that an old command completion and receipt cannot contaminate its replacement.
  Its test scope observes pending assertions immediately, attempts both browser
  and host cleanup, and reports the test-body failure first, retaining pending
  command and cleanup errors alongside it.
  `test/browser/replacement-test-scope.test.ts` checks those failure paths without
  launching a browser. This improves diagnosis; it does not establish the cause
  of a past control-connection failure.
- Existing owned-browser, fault, recovery and resource checks retain their separate
  coverage. Automated map tests use local tiles.

These checks establish one connected viewer's lifecycle. They do not establish
LAN reachability, native phone behaviour, multi-viewer isolation or access roles.
