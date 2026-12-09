# ZooGlass embedded 0.1.3

Published to Maven Central on 9 December 2026 as
`io.zooglass:zooglass-embedded:0.1.3`, for Java 25.

This release adds `EmbeddedRuntime.registerView(String)` and the new
`ViewRegistrationResult` enum: `REGISTERED`, `UNCHANGED` and `CONFLICT`. An application
can add a view against its existing configured sources without replacing the runtime.
Existing public declarations and the five pinned dependencies are unchanged from 0.1.2.

Registration is add-only and starts with new input; earlier events are not backfilled.
An identical normalized definition is unchanged; a valid different definition with
the same identifier conflicts. For SQLite recovery, retain the compatible view
catalogue and durably record pending registration intent before calling the API.
SQLite commits registration before returning success. After an interrupted call,
reopen the store with compatible expanded startup configuration that includes the
intended addition, then retry that definition to reconcile the outcome. The
[registration walkthrough](../../examples/embedded-registration/README.md) demonstrates
this in separate Java processes; the [integration guide](integration-guide.md#register-a-view-after-startup)
explains cutover, subscriptions and failure handling.

Two clean builds from source commit
`44dfe50d859958da000d8db57f4e632764468f58` produced identical library, POM,
sources and Javadoc payloads. Compatibility passed against the pinned published
0.1.2 baseline: all prior API declarations and dependency bytes matched, and both
the frozen consumer bytecode and separately recompiled source reopened copies of
the old SQLite store and continued correctly. The exact method and enum addition
is explicitly classified by the [compatibility gate](compatibility.md).

All eleven consumer checks passed against the actual staged repository and again
against public Maven Central, with downloaded payloads matching the signed bundle.
The [release evidence index](releases/0.1.3.json) records hashes and links to
reproducibility, compatibility, signing and consumer reports. The
[registration qualification report](registration-qualification.md) retains the
concurrency, recovery and bounded cost evidence.

Before upgrading SQLite, stop the sole owner and take a consistent backup. Upgrade
qualification is directional: older binaries are not promised to reopen a store
written by 0.1.3, including registered views. Rollback restores the backup with the
old binary and may lose subsequent writes. The [release policy](../../docs/design/embedded-release.md)
describes the supported profile and upgrade limits.
