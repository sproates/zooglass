# ZooGlass embedded 0.1.3: release candidate

Status: candidate preparation; 0.1.3 is not yet published. Release approval and
successful public verification are separate from this qualification.

This candidate adds `EmbeddedRuntime.registerView(String)` and the new
`ViewRegistrationResult` enum: `REGISTERED`, `UNCHANGED` and `CONFLICT`. An application
can add a view against its existing configured sources without replacing the runtime.
Existing public declarations are unchanged. Java 25 and the five pinned dependencies
remain unchanged from 0.1.2.

Registration is add-only. It does not add sources, replace or remove definitions,
or backfill earlier events. An identical normalized definition is unchanged; a
valid different definition with the same identifier conflicts. The application
owns its desired view catalogue and records any pending registration intent before
calling the API when it needs crash recovery. SQLite commits registration before
returning success; an interrupted call can have an uncertain outcome. Reopen the
same store with compatible expanded startup configuration that includes the intended
addition, then retry the exact definition to reconcile it. Memory is not durable.

See the [registration walkthrough](../../examples/embedded-registration/README.md)
and [finite qualification report](registration-qualification.md) for receipt,
subscription, restart and failure behaviour. Existing ownership, capacity and
embedded-profile limits remain in force. This is not distributed registration,
arbitrary runtime reconfiguration or a transaction with application state.

The release compatibility gate checks the exact classified addition against the
pinned published 0.1.2 baseline. All previous API declarations and dependency bytes
must match, and the old bytecode and separately recompiled consumer must both reopen
copies of the old SQLite store and continue correctly. These checks are required
before signing; this candidate note does not claim they have completed for a signed release.

Before upgrading SQLite, stop the sole owner and take a consistent backup. Upgrade
qualification is directional: older binaries are not promised to reopen a store
written by 0.1.3, including registered views. Rollback restores the backup with the
old binary and may lose subsequent writes. The [release policy](../../docs/design/embedded-release.md)
and [compatibility procedure](compatibility.md) describe the evidence and limits.
