# Sports browser source map

Each box is a source file. Solid arrows are imports or labelled asset loads.
Paths are relative to `demos/live-sports/` except
the shared snapshot client. The accepted `prototype/` remains a separate static
reference; live pages never load its fixtures.

```mermaid
flowchart TB
  page["pages/index.html"] -->|loads requirements gate| startup["pages/startup.js"]
  page -->|accepted responsive layout| styles["pages/styles.css"]
  startup -->|loads module on supported browsers| app["src/app.ts"]
  app -->|owns presentation state| model["src/model.ts"]
  app -->|coalesces DOM rendering| view["src/view.ts"]
  view -->|presentation rules| model
  app -->|interactive commands and run generations| controls["../vehicle-tracker/src/playback-controls.ts"]
  app -->|passive subscriptions| connection["../shared/viewer.ts"]
  connection -->|updates presentation state| model
  connection -->|nine fixed subscriptions| protocol["../../clients/browser/zooglass-browser.ts"]
  connection -->|adapt exact values for display| presentation["../shared/presentation.ts"]
```

`model.ts` retains at most nine complete view/entity snapshots. Its presentation
rules filter baseline facts from scorer lists, gate scores against both fields'
retirement floors/counts and compare explicit market basis with observed source
progress. It neither adds scores nor reconciles revisions.

The [browser viewer](../../../clients/browser/README.md) owns the socket,
baseline admission, saved values and retry budget. The shared demo binding
manages page visibility, the Retry button and observation events. It waits for
all nine baselines before calling the connection live. Only decimal odds use
approximate conversion. Scores, sequence numbers and counters must be safe integers.

`app.ts` binds selection and navigation, batches repaint requests and polls a
separate bounded notice feed. `view.ts` retains keyboard focus and open details
through repainting, renders supplied fields, and labels saved or transitional
state. Failure details stay in terminal output; the page reports the stopped run.

See the [Workbench host map](../../../workbench/docs/source-map.md#sports-continuous-browser)
for service/source ownership. No browser source publishes events or owns producer
state. Closing a viewer does not stop the synthetic matches.

In interactive mode, the shared `playback-controls.ts` module keeps command state
separate from data subscriptions. A Reset generation closes the old data client,
clears retained snapshots, and subscribes afresh when the replacement run is ready.
Controls never supply match values. Continuous pages omit the controls panel.

Final acceptance checks this same consumer after three completed cycles: the first
nine snapshots for returning and late viewers must replace old state, including
supplied scores, floors and progress. The [acceptance record](../../../docs/verification/2026-11-13-sports-acceptance.md)
links the tests and clean-command captures; no new client reducer is introduced.
