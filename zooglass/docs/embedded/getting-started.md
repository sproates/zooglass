# Embed ZooGlass in a Java application

Use the embedded library when your Java application should own the views and their
lifecycle. It runs the same reconciliation and storage implementation as the service,
inside your JVM. Your application supplies publications and reads snapshots or a
bounded stream of updates. If a worker needs every intermediate revision,
see [durable output with SQLite](subscriptions.md#keep-every-change-while-a-worker-is-offline).

This manual describes ZooGlass {{version}}. Use the matching Maven dependency for the
published release; when reviewing an unpublished candidate, use its prepared
library. Existing published versions have their own documentation. Use Java 25
and the ordinary classpath.

## Add the dependency

Add this dependency to your application's Maven POM:

```xml
<dependency>
  <groupId>io.zooglass</groupId>
  <artifactId>zooglass-embedded</artifactId>
  <version>{{version}}</version>
</dependency>
```

Maven resolves the library's JSON, logging API and SQLite driver dependencies.
The supported application API is `io.zooglass.embedded`. Choose a logging provider
in your host application if you need its library diagnostics. ZooGlass does not
install a logging provider or fetch data from external systems by itself.

## Run an order summary

Save the following program as `QuickStart.java`. It uses two sources that both
identify `order-42`, so no mapping is needed. The summary exposes data only after
both the order and payment fields have contributed. With no arguments it uses
memory; pass a local database path to try SQLite persistence.

```java
import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import java.nio.file.Path;

public class QuickStart {
    public static void main(String[] args) {
        boolean persistent = args.length == 1;
        if (args.length > 1) throw new IllegalArgumentException("Use zero args or one SQLite path");
        String configuration = """
            {
              "contractVersion": 2,
              "storage": "%s",
              "maxStreams": 16,
              "identityWindow": 32,
              "maxHistoryEntries": 8,
              "delivery": {
                "slowClient": "disconnectOnOverflow",
                "maxQueuedMessages": 8,
                "maxQueuedBytes": 65536
              },
              "sources": [
                {"id": "orders", "epoch": "example-1"},
                {"id": "payments", "epoch": "example-1"}
              ],
              "views": [{
                "id": "summary",
                "publication": {
                  "mode": "requireContributions",
                  "fields": ["order", "payment"],
                  "maxPendingEntities": 8
                },
                "fields": {
                  "order": {"sourceId": "orders", "type": "order", "mode": "latestBySequence"},
                  "payment": {"sourceId": "payments", "type": "payment", "mode": "latestBySequence"}
                }
              }]
            }
            """.formatted(persistent ? "sqlite" : "memory");
        String order = """
            {"sourceId":"orders","epoch":"example-1","sourceEntityId":"order-42",
             "publicationSequence":1,"type":"order","payload":{"total":19.95}}
            """;
        String payment = """
            {"sourceId":"payments","epoch":"example-1","sourceEntityId":"order-42",
             "publicationSequence":1,"type":"payment","payload":{"paid":19.95}}
            """;
        var options = persistent
                ? EmbeddedOptions.sqlite(Path.of(args[0]), 1)
                : EmbeddedOptions.memory(1);
        try (var runtime = EmbeddedRuntime.open(configuration, options)) {
            System.out.println("Order: " + runtime.publish(order));
            System.out.println(runtime.snapshot("summary", "order-42").orElseThrow().json());
            System.out.println("Payment: " + runtime.publish(payment));
            System.out.println(runtime.snapshot("summary", "order-42").orElseThrow().json());
        }
    }
}
```

From the Maven project directory containing the dependency and `QuickStart.java`,
resolve runtime dependencies and run the source file:

```sh
mvn dependency:copy-dependencies -DincludeScope=runtime -DoutputDirectory=lib
java --enable-native-access=ALL-UNNAMED --class-path "lib/*" QuickStart.java
```

Java compiles this small application on launch; it does not build ZooGlass. The
native-access option also permits SQLite when you use the persistent variant.

The order receipt is `applied`. Its snapshot has empty `data` and waiting publication
status because payment has not arrived. After payment the snapshot is ready and
contains:

```json
{ "order": { "total": 19.95 }, "payment": { "paid": 19.95 } }
```

The program prints the full snapshot with provenance and status, not just `data`.
JSON field order is not significant. Ready means that the configured contributions
are present; ZooGlass has not verified the payment with a bank or completed your
business transaction.

## Keep the view across a restart

Create a directory for local state and run the same program twice:

```sh
mkdir state
java --enable-native-access=ALL-UNNAMED --class-path "lib/*" QuickStart.java state/orders.sqlite
java --enable-native-access=ALL-UNNAMED --class-path "lib/*" QuickStart.java state/orders.sqlite
```

The first run returns `committed` receipts. The second opens the existing store and
returns `duplicate` / `alreadyCommitted` for both publications. Its first snapshot
already contains the recovered payment: the repeated order does not reset the view.
Use a new database path for a fresh walkthrough. Only one runtime may own that
SQLite file at a time.

## Adapt the configuration

`EmbeddedOptions.memory(1)` or `.sqlite(path, 1)` selects owned storage and allows
one active subscription. The number is not an entity limit or a worker count.
The JSON `storage` must agree with the options. Configuration is validated before
storage and timers open.

Each field chooses its input and update strategy. `latestBySequence` keeps the
highest sequence within the source stream; it does not sum payloads. If the order
and payment systems use different keys, configure an explicit fixed entity mapping.
Use retained facts for independently identified contributions, corrections and sums.

The [configuration reference](../configuration.md) describes the shared strategies.
The embedded profile supports memory and local SQLite, and uses
`disconnectOnOverflow` delivery. Service deployment settings such as network access
policy and HA ownership belong to the standalone service. Authored templates must
be explicitly expanded into runtime JSON before calling `open`.

Next, read [receipt decisions and application ownership](lifecycle.md),
[consuming updates](subscriptions.md) and [progress, facts and registration](controls.md).
The API reference tab provides the hosted Javadoc for this edition.
