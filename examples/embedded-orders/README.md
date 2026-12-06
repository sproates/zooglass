# Orders and payments in one JVM

An order arrives before its payment. The application holds the order summary
until both have arrived, then handles a second payment with no known order.
It uses the [embedded Java API](../../zooglass/embedded/README.md), a local SQLite
file and a single pull subscription. No service process or broker is needed.

Read [EmbeddedOrders.java](src/main/java/example/EmbeddedOrders.java) alongside the
[view configuration](configuration.json) and [three publications](publications.json).
The [application POM](pom.xml) declares ZooGlass and Jackson. The application uses
Jackson to read the example inputs and inspect the public snapshot JSON.

## Prepare once

Use JDK 25 and Python 3.9 or later. From `examples/embedded-orders/`, prepare the
shared production classes, the local embedded JAR and the example. Skip the Maven
command if the current service and runtime classifier are already packaged.

```sh
(
  cd ../../zooglass &&
  ./mvnw --batch-mode clean package -DskipTests &&
  python3 embedded/prepare.py
)
```

## Run the prepared application

Run from the same directory in a POSIX shell. Use a new path on a local
filesystem each time. The application refuses an existing file and leaves the
database in the temporary directory for inspection.

```sh
work=$(mktemp -d)
java --enable-native-access=ALL-UNNAMED \
  -cp '../../zooglass/embedded/target/proof/example-classes:../../zooglass/embedded/target/proof/lib/*' \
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
