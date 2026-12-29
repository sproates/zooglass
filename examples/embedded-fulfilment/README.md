# Catch a reservation that disappeared

A paid order was on hold when the fulfilment worker went offline. It is
still on hold when the worker returns. Did anyone reserve it in between?

Run the two histories below. Both end at the same order state. Only one
leaves a review and its withdrawal in the fulfilment database.

This example uses the [embedded output API](../../zooglass/embedded/durable-output.md) introduced in 0.1.6.
It needs Java 25 and two local SQLite files. There is no service to start.

## Try it

[Prepare the development library](../../zooglass/embedded/README.md#prepare-and-verify)
from this checkout first. From this directory, in a POSIX shell, run:

```sh
sh prepare.sh
work=$(mktemp -d)
run_worker() {
  java --enable-native-access=ALL-UNNAMED \
    -cp 'target/classes:../../zooglass/embedded/target/proof/lib/*' \
    example.Fulfilment "$1" configuration.json "$work/$2"
}
run_worker reserved first
run_worker drain first
run_worker drain first
run_worker unavailable second
run_worker drain second
```

Each producer creates a new directory. It pins the feed ID in
`fulfilment.sqlite`, publishes five changes into `views.sqlite` and exits.
The first drain reopens both files and prints:

```text
1 snapshot only
2 snapshot only
3 snapshot only
4 review order-42
5 withdraw order-42
Acknowledged through 5
```

The [view](configuration.json) waits for the order, payment and stock.
The first two revisions hide the data. At revision 3 the order is open,
payment has cleared and stock is held. At 4, stock is reserved. At 5 it
returns to held. Draining again prints only the acknowledgement position.
The second history substitutes unavailable for reserved, so all five
revisions are snapshots without review actions.

With the SQLite CLI you can inspect the work directly:

```sh
sqlite3 "$work/first/fulfilment.sqlite" 'SELECT * FROM reviews ORDER BY revision'
sqlite3 "$work/second/fulfilment.sqlite" 'SELECT * FROM reviews ORDER BY revision'
```

## Where a retry is safe

[The worker](src/main/java/example/Fulfilment.java) reads one head at a time.
[The destination](src/main/java/example/Inbox.java) commits three things together:

- The exact envelope in `inbox`, keyed by offset within the single pinned feed.
- The current order's eligibility and a pointer to that envelope in `orders`.
- A `reviews` row whenever eligibility changes.

Only then does the worker acknowledge the offset in ZooGlass. A crash before
commit rolls back all three writes. A crash after commit can deliver the same
head again. The worker checks the stored envelope before acknowledging the
duplicate. A conflicting copy, wrong feed or gap stops processing.

This protects the local database work. Sending an email or booking a shipment
would need a separate retry and idempotency contract. Use one trusted owner
and one serial worker. Keep the files together and never restore one
independently. Matching positions alone cannot detect a forked history.
A failed setup needs investigation before accepting input.

The example retains every destination row so you can inspect the history.
Plan destination retention separately. While the worker is away the owner
buffers up to 4,096 records or 16 MiB, with a 64 KiB per-record limit.
A full feed can block new publications. See [limits and recovery](../../zooglass/embedded/durable-output.md)
and the [cost comparison](qualification.md).

## Verify recovery

After preparation, run `python3 verify.py -v` here. It uses temporary files
and prepared classes. The [probe](src/test/java/example/DeliveryProbe.java)
halts a child JVM at the real JDBC commit boundary. Only the test classpath
contains that probe.
