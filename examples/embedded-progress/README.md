# Embedded source progress walkthrough

This Java 25 application runs ZooGlass inside its own process. It receives positions,
declares source watermarks and checks what happens when a missing position arrives
late. A second Java process reopens SQLite and verifies the retained state before
retrying any controls. No ZooGlass server is started.

Use contiguous tracking only when the source assigns a contiguous sequence to each
original entity. An offset shared by several entities is not that promise. A
watermark describes sequence progress, not business completion or source health.

## Prepare once

From `zooglass/`, prepare the library and both examples explicitly:

```sh
./mvnw --batch-mode package -DskipTests
python3 embedded/prepare.py
python3 embedded/verify.py
```

If the production JARs are already current, skip the first command. Preparation
resolves this example's own [POM](pom.xml) in an isolated Maven repository and
compiles its source against the plain library and audited dependencies. Verification
only runs prepared code. See the [embedded guide](../../zooglass/embedded/README.md#prepare-and-verify)
for offline cache reuse and local Maven installation.

## Run creation and recovery separately

From `examples/embedded-progress/`, use a new temporary directory:

```sh
work=$(mktemp -d)
java --enable-native-access=ALL-UNNAMED \
  -cp '../../zooglass/embedded/target/proof/progress-classes:../../zooglass/embedded/target/proof/lib/*' \
  example.EmbeddedProgress configuration.json publications.json controls.json "$work/progress.sqlite" create

java --enable-native-access=ALL-UNNAMED \
  -cp '../../zooglass/embedded/target/proof/progress-classes:../../zooglass/embedded/target/proof/lib/*' \
  example.EmbeddedProgress configuration.json publications.json controls.json "$work/progress.sqlite" reopen
```

On Windows use `;` between classpath entries and choose a writable temporary path
instead of the shell's `mktemp`. Each command ends with `Embedded progress create
passed` or `Embedded progress reopen passed`. Creation refuses an existing database;
reopening refuses a missing one. Keep the file until both commands finish, then
remove the temporary directory when you no longer need it.

## What to observe

The [configuration](configuration.json) gives `fleet` and `depot` separate tracked
sequences starting at 40. The `positions` view has two fleet history fields: `accept`
accepts late publications, while `reject` refuses those behind the watermark. Its
`depot` field keeps the latest value from that independent source. The small fixed
[publications](publications.json) and [controls](controls.json) contain the inputs;
the Java application owns their walkthrough order.

1. Fleet sends 40 and 42 for `car-gap`. Position 41 is provisionally missing.
2. Fleet advances through 42. Position 41 becomes confirmed missing; the control
   does not invent its value.
3. Position 41 arrives late. `accept` contains 40, 41 and 42; `reject` still contains
   40 and 42. The source promise becomes violated and stays violated after recovery.
4. Fleet sends 40, 41 and 42 for `car-complete`, then advances through 42. This
   stream is complete through 42. Depot is still unseen for that entity.
5. Depot sends its own 40 and advances through 40. Its progress is independent;
   fleet's watermark never completed the depot stream.

The application checks complete publication and control receipts against explicit
expected values. On reopening, it checks the recovered view versions and values,
violated/complete progress and subscription baselines before sending controls.
Latest-equal retries retain watermark versions 3, 8 and 10 and deliver no new
snapshot. Fleet's lower boundary 41 is rejected as `backwardsWatermark`; depot's
39 is below its configured start and is rejected as `invalidProgress`. Both leave
the recovered state unchanged.

This proves separate-process orderly recovery for this finite example. It is not a
crash, throughput, arbitrary-configuration or distributed-transaction test. The app
owns lifecycle and an exclusively held local SQLite database; another application
transaction does not share its commit. Read the [source progress contract](../../zooglass/docs/source-progress.md)
and [qualification report](../../zooglass/embedded/qualification.md) for limits.
