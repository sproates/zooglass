# Order browser source map

The page displays complete ZooGlass snapshots. It never chooses a source winner,
reorders publications, computes freshness or reconstructs missing events.
Paths below are relative to the repository root. Boxes are source files; arrows
name the dependency's purpose.

```mermaid
flowchart TB
  html["demos/order-tracker/pages/index.html"]
  startup["demos/order-tracker/pages/startup.js"]
  app["demos/order-tracker/src/app.ts"]
  connection["demos/shared/viewer.ts"]
  controls["demos/order-tracker/src/controls.ts"]
  app -->|interactive commands, recovery witness and run replacement| controls
  controls -->|re-exports shared control client| sharedControls["demos/vehicle-tracker/src/playback-controls.ts"]
  protected["demos/order-tracker/src/protected.ts"]
  protected -->|scoped protected subscription| protocol
  protected -->|clears retained snapshots on loss| model
  protected -->|renders protected values and clearing| view
  model["demos/order-tracker/src/model.ts"]
  view["demos/order-tracker/src/view.ts"]
  protocol["demos/vehicle-tracker/src/subscription-client.ts"]
  html -->|loads classic capability gate| startup
  startup -->|loads supported application module| app
  app -->|opens twelve fixed subscriptions| connection
  connection -->|subscribes to public views| viewer["clients/browser/zooglass-browser.ts"]
  connection -->|adapts exact values| presentation["demos/shared/presentation.ts"]
  connection -->|replaces display values| model
  app -->|reads view and entity identities| model
  app -->|coalesces rendering per frame| view
  view -->|reads values and supplied metadata| model
```

`model.ts` retains only the latest snapshot for each of twelve view/entity pairs.
New connection generations require fresh baselines; their versions are never
compared with the old connection. Empty or waiting snapshots replace old values.
`view.ts` uses snapshot freshness and missing ranges directly and compares cycle
labels only to explain synthetic slot reuse. It restores keyboard focus and open
disclosures across updates.

The [browser viewer](../../../clients/browser/README.md) owns the public
connection, admission order, recovery budget and saved values. The shared
demo binding handles page visibility, Retry and Workbench observations.
The Order app records the first snapshot per pair for the interactive
recovery check independently of subsequent screen updates.

The separate protected acceptance binding still exercises individual
subscribe commands through the vehicle protocol client. It clears the
model and rendered page on loss and requires fresh admission. The normal
demo uses public data only.

`app.ts` separately polls the bounded simulator notice feed. Notices describe
scheduled deliveries, not runtime conclusions, and never feed the snapshot model.
`controls.ts` re-exports the shared `playback-controls.ts` client used by Sports
and Order. It maintains a separate, bounded control connection only in interactive
mode. It sends Step/Play/Pause/Reset commands and displays checked progress.
A changed run generation clears the snapshot model and closes its old data client;
new subscriptions start when the replacement run is ready. Controls never provide
view values. During recovery, `app.ts` sends observed loss and the first snapshot
for each pair back to the bounded witness; these observations never supply values
to the renderer. No playback controls are present in continuous mode.

The [Workbench source map](../../../workbench/docs/source-map.md#order-service-and-browser-composition)
shows service/process ownership and the read-only data proxy. The accepted static
prototype remains in `prototype/` as a visual reference.

The [final browser acceptance](../../../workbench/test/browser/order-browser.test.ts)
records connection observations outside the shipped model and checks the first
snapshot for every pair after three cycles stop. Test observation history is not
retained by the production page. The [acceptance record](../../../docs/verification/2026-11-12-order-acceptance.md)
distinguishes these checks from the longer service-only soak.
