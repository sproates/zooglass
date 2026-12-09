# Orders and payments in one JVM

An order arrives before its payment. The application holds the order summary
until both have arrived, then handles a second payment with no known order.
It uses the [embedded Java API](../../zooglass/embedded/README.md), a local SQLite
file and a single pull subscription. No service process or broker is needed.

Read [EmbeddedOrders.java](src/main/java/example/EmbeddedOrders.java) alongside the
[view configuration](configuration.json) and [three publications](publications.json).
The [application POM](pom.xml) declares ZooGlass and Jackson. The application uses
Jackson to read the example inputs and inspect the public snapshot JSON.

## Use the published library

Use JDK 25. From this example's directory in a ZooGlass checkout, run:

```sh
../../zooglass/mvnw --batch-mode compile \
  org.apache.maven.plugins:maven-dependency-plugin:3.9.0:copy-dependencies \
  -DincludeScope=runtime -DoutputDirectory=target/lib
```

The [POM](pom.xml) defaults to released `io.zooglass:zooglass-embedded:0.1.0`
from Maven Central. This compiles only this consumer application; it does not
build ZooGlass. If you copy the example into your own project, use your installed
`mvn` or Maven wrapper instead. Follow the [integration recipe](../../zooglass/embedded/integration-guide.md)
when adapting its configuration and receipt handling.

## Run the application

Run from the same directory in a POSIX shell. Use a new path on a local
filesystem each time. The application refuses an existing file and leaves the
database in the temporary directory for inspection.

```sh
work=$(mktemp -d)
java --enable-native-access=ALL-UNNAMED \
  -cp 'target/classes:target/lib/*' \
  example.EmbeddedOrders configuration.json publications.json "$work/orders.sqlite"
```

On Windows, separate the classpath entries with `;` and supply a fresh database
path in an existing directory. A warning about the missing SLF4J provider is
expected because this example supplies no logging backend.

## What to look for

1. At version 1 the order is committed. The summary reports `waiting` and keeps
   its data empty because the payment is still missing.
2. The mapping from `payment-500` to `order-100` makes the summary `ready` at
   version 2. The application deliberately left the baseline and first update
   unread. The next update exceeds the two-item limit and closes that subscription
   with `OVERFLOW`. A new handle receives the current summary with 19.95 due and
   19.95 paid. It does not replay the missed updates.
3. At version 3 SQLite commits `unmapped-payment`. The `payment-details` view
   accepts 7 and `summary` rejects the contribution with `unknownEntityMapping`.
   The order stays at version 2. Check each target before treating a commit as
   success for your application.
4. The application closes the runtime, reopens the same file in this JVM and
   retries the same three publication strings. It checks the recovered views,
   original target outcomes and duplicate versions 1, 2 and 3. The last line is
   `Embedded orders passed`.

## Contributor qualification

To test unpublished ZooGlass changes, use the separate
[prepare and verify workflow](../../zooglass/embedded/README.md#prepare-and-verify).
It explicitly overrides the example's release version with the prepared candidate
and runs the compiled examples from its proof directory. Do not use the Central
commands above as evidence that an unpublished candidate works.
