# Run, monitor and recover the service

A deployment owns the ZooGlass process, its configuration and its storage. Keep
these together so that a restart uses the intended view definitions and database.
This guide uses the extracted {{version}} distribution and a local SQLite example; the
[HA operator guide](../ha-operations.md) covers PostgreSQL ownership and failover.

## Choose storage deliberately

Memory storage is useful for a disposable walkthrough or a view that the application
can rebuild. Both view state and duplicate identities disappear with the process.
SQLite retains committed state and receipts in a local database owned by one service
process. PostgreSQL belongs to the explicit HA deployment profile; selecting a
storage name alone does not turn the standalone process into an HA deployment.

Use absolute configuration and database paths in a supervised deployment. Give the
service account permission to read configuration and write its own state directory.
Keep state outside a replaceable release directory. ZooGlass does not fetch events
from your source systems by itself: applications or adapters own that connection
and their retry/checkpoint state.

## Start with persistent state

From the extracted distribution directory, create a new directory for this example:

```sh
mkdir state
java --enable-native-access=ALL-UNNAMED -jar zooglass-{{version}}.jar \
  --server.address=127.0.0.1 --server.port=8080 \
  --zooglass.config="file:$PWD/examples/sales-sqlite.json" \
  --zooglass.database="$PWD/state/sales.sqlite"
```

Stop any earlier service using port 8080 first. In PowerShell use one line and
`$((Get-Location).Path)` instead of `$PWD`. The parent directory must exist; ZooGlass
creates the database if it is absent. Use local storage and one owner per file.

After `/actuator/health` reports `UP`, run:

```sh
node examples/run-example.mjs sales
```

This creates a sale, corrects its amount, adds another sale and withdraws the first.
The final view retains one item and a total of 5. Each accepted publication receives
a `committed` receipt. That means persistent acceptance; the memory example's
`applied` receipt does not claim persistence.

Press Ctrl-C, wait for process exit, then run the same service command again. After
health returns `UP`, check recovery:

```sh
node examples/run-example.mjs sales-restart
```

The client checks the recovered total and retries the withdrawal. The receipt must
be `duplicate` with reason `alreadyCommitted`. Use a new empty state directory to
repeat the complete Sales walkthrough; don't run its first phase against a database
that already contains those identities.

## Shut down safely

For an interactive process, use Ctrl-C. For a supervised process, ask the supervisor
to stop its service and wait for exit; on POSIX systems a targeted SIGTERM is the
normal termination request. Avoid broad process-name kill commands. ZooGlass's
shutdown path closes runtime resources, but a `service.stopping` log means shutdown
has begun, not that cleanup has completed. Check for `storage.close_failed` and
confirm the process has exited before opening its database elsewhere.

A shutdown or lost connection can interrupt receipt delivery after commit. Producers
must retain the original publication until its outcome is known and retry with the
same identity and content after reconnecting. Do not assign a new sequence merely
because the acknowledgement was lost. Subscribers reconnect with a fresh snapshot;
there is no replay cursor for the live-view endpoint.

## Monitor readiness and failures

Use `GET /actuator/health` to check service health. The standalone storage contributor
reports `DOWN` when storage becomes unavailable. A receipt says what happened to
one publication; a health response does not prove that a particular publication
committed, nor that every upstream source is current.

Capture console output through your supervisor. Structured output is available by
adding this startup argument:

```text
--logging.structured.format.console=logstash
```

ZooGlass operational records use logger `io.zooglass.operations`, an `event` field
and a process-local `instanceId`. Start with these signals:

| Signal | Action |
| --- | --- |
| `service.ready` | Check the reported storage/access modes match the deployment. |
| `service.start_failed` | Inspect startup output and deployment settings. Very early failures may occur before logging starts. |
| `storage.unavailable` | Pause new work, investigate storage and restart for recovery. |
| `receipt.send_failed` | Reconnect and retry the retained identity; it may already be committed. |
| `delivery.close_requested` | Have the viewer reconnect and obtain a fresh baseline; investigate capacity if repeated. |

Repeated operational records are bounded, so log counts are not complete event or
failure counts. See [operational logging](../operational-logging.md) for levels,
fields, privacy and suppression. Framework logs have their own policies. For
application monitoring, also track producer receipt failures, retry backlog,
viewer reconnects and the freshness/readiness status of the views you depend on.
These are application measurements, not a claim that ZooGlass exports those metrics.

## Recover after storage failure

A SQLite write or commit failure makes the store unavailable. ZooGlass does not
silently switch to memory or continue after a rolled-back write. Resolve the storage
condition and restart with the same database and compatible configuration. Wait for
health, inspect the recovered view, then retry unresolved publications with their
original identities. An interrupted request may have committed even if its caller
received no receipt.

Startup rejects an unavailable database, unknown schema, incompatible configuration
or invalid recovered state. Preserve the database and logs for diagnosis. Deleting
the database creates an empty service; it is not recovery of the previous state.

## Back up and restore SQLite

Stop the service and confirm it has exited before taking a filesystem backup. Copy
the complete state directory, preserving any SQLite sidecar files that remain, and
save the exact configuration and service version with it. Do not copy only the main
database while it is running, remove WAL files, or use a second process to open the
same database. Protect backups as application data.

Restore into a separate local directory while the service is stopped. Start the
matching service version with the saved configuration and restored database path.
Check health and representative snapshots before reconnecting producers and viewers.
A backup restores the identities and state present at its capture time. Later
publications require source replay; establish the source's retained history and
checkpoint procedure before relying on a backup for disaster recovery.

Rehearse restoration before depending on it. These instructions describe a stopped
backup, not a live-backup facility or a guarantee against filesystem or hardware
failure. [SQLite storage](../sqlite-storage.md) explains schema migration, receipt-age
recovery, tenant ownership and compatibility rules.

## Change configuration and upgrade

Run `config check` against the proposed configuration first, then review the effective
settings with `config explain`. These commands do not open the existing database
and therefore cannot certify restart compatibility.

For SQLite, existing definitions, source epochs and capacity limits must remain
compatible. Adding sources or views is permitted; changing or removing existing
ones is not a general migration mechanism. New views start empty and retries of old
publications do not backfill them. If views were registered at runtime, retain their
expanded definitions in the configuration used for restart.

Before an upgrade, stop the service and preserve a backup plus the old binary and
configuration. Read the selected version's migration notes. A newer schema can
prevent an older binary from reopening the database; rollback may require the
pre-upgrade backup and a plan to replay later source activity. Test the intended
upgrade and rollback with a copy before changing the live deployment.
