# Local Fleet operator session

This is the protocol stage of the [operator design](../../docs/plans/fleet-operator.md).
Use [continuous driving](continuous-driving.md) for the automatic map. The
operator session currently serves a plain status page and WebSocket endpoints.
It does not yet include the map controls.

After the [usual preparation](continuous-driving.md#start-from-a-fresh-checkout),
run `npm run demo -- vehicle-tracker --operator` in Workbench. Open the printed
loopback address. No additional flags or LAN binding are supported. Keep the
terminal open. Closing a tab leaves the six cars running. Ctrl+C stops the run.
A source failure ends the session and reports the failure in the terminal.

## Change a feed

In the status page's browser console, connect to the local controller.

```js
const control = new WebSocket(`ws://${location.host}/operator`);
let state;
control.onmessage = (event) => {
  state = JSON.parse(event.data);
  console.log(state);
};
function change(command) {
  const { runId, revision } = state;
  control.send(JSON.stringify({ runId, revision, ...command }));
}
```

Wait for the initial state. Try one command at a time and wait for
`pending` to clear before the next.

```js
change({ kind: "set", carId: "car-2", interval: 6 });
```

Each car starts at interval `1`. Choose `6` for every sixth tick or
`"silent"` to stop publishing while the journey continues. A tick includes
publication receipts and a one-second wait. Use `change({ kind: "restore" })`
to resume normal reporting across the fleet. At interval 1,
`change({ kind: "delay", carId: "car-2" })` holds one report for five ticks.
The affected feed and fleet restore are locked until release.

## Read the result

Open a separate subscription on the same page. Watch
`status.fields.position.freshness` for each limit. Compare report numbers
before comparing readings because the two views update independently.

```js
const views = new WebSocket(`ws://${location.host}/views/live`);
views.onmessage = (event) => console.log(JSON.parse(event.data));
views.onopen = () => {
  for (const viewId of ["fleet-3s", "fleet-10s"]) {
    views.send(
      JSON.stringify({ action: "subscribe", viewId, entityId: "car-2" }),
    );
  }
};
```

## Shared state and limits

- All local tabs share control. Each connection receives the full current state.
  A successful request reserves a revision immediately and broadcasts the pending
  command and zero-based effective tick. Application updates the active feeds.
  A held report number and the last confirmed release describe simulator activity.
  Only live view updates establish what ZooGlass shows.
- A rejected command returns the current state with a `rejected` reason to its
  sender. Refresh from that state. On disconnect reconnect for a fresh snapshot.
  Never replay automatically. A changed run ID means a new session.
- The host checks the exact origin, host and route. Each route admits eight
  connections. Commands are text JSON up to 1 KiB. Binary or oversized messages
  close the control socket. Slow controls with over 64 KiB of pending output
  are disconnected. Use only on a trusted local machine.
