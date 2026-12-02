# Java publication client

This small Java 25 module provides the publication boundary for the planned Kafka
upstream adapter. It prepares immutable publication bytes, delivers them through
ZooGlass's protected loopback operator endpoint and validates the returned receipt.
It has no Kafka or service-runtime dependency and is not a published SDK.

A durable receipt says ZooGlass retained the publication outcome. It does not say
that every field your application requires was accepted. Check both before making
an upstream checkpoint decision:

```java
var publication = PreparedPublication.prepare(originalUtf8Bytes, 64 * 1024);
// Persist publication.bytes() and the required-target policy before sending.
try (var producer = new Producer(new ProducerSettings(origin, bearer))) {
    switch (producer.deliver(publication)) {
        case DeliveryResult.Received delivered -> {
            var receipt = delivered.receipt();
            var assessment = receipt.assess(List.of(
                    new Receipt.RequiredTarget("orders", "order-42", "status")));
            if (receipt.durable() && assessment.status().equals("passed")) {
                // Persist resolution before advancing the upstream checkpoint.
            } else {
                // Retain the publication and evidence for an explicit decision.
            }
        }
        case DeliveryResult.Unresolved unresolved -> {
            // Retain the original bytes. A send may already have committed.
        }
    }
}
```

Import the types from `io.zooglass.client` and `java.util.List`. The caller owns
its journal, retention limits, recovery and checkpoint ordering. This module does
not provide those facilities or turn an unresolved delivery into a new identity.

## Delivery contract

The endpoint is exactly `http://127.0.0.1:<port>`. Connections bypass the process's
proxy selector, do not follow redirects and send the configured bearer only to
that endpoint. Remote TLS, HA discovery and broker credentials are outside this
profile. Do not expose the operator endpoint externally.

A producer allows one synchronous delivery at a time. Use a dedicated thread,
including a virtual thread, when the application must remain responsive. Interrupt
that thread to cancel the episode; its interrupt flag is preserved. `close()` is
terminal and cancels the active attempt or retry wait. Cancellation cannot undo a
publication already handed to the socket. `mayHaveSent` preserves that ambiguity.

Retries use the same validated original text. By default there are at most three
attempts, a five-second attempt deadline and a thirty-second episode deadline,
including retry waits of 250 and 500 milliseconds. These bounds can be reduced.
The publication limit defaults to 64 KiB and the receipt limit to 1 MiB; either can
be configured from 1 byte to 16 MiB. Raw and expanded JSON limits apply, with depth
64 and at most 4,096 decimal digits. Receipt accumulation is bounded across text
fragments. These are application limits, not a bound on the JDK's total network or
process memory.

Access denial, malformed receipts, identity mismatch and protocol failures stop
retries. Network loss, timeout and `failed/processingFailure` can retry within the
remaining budget. The last processing-failure receipt remains available in an
unresolved result. Receipts and target outcomes are immutable; missing legacy
duplicate evidence produces `unknown`, never assumed success. Memory receipts are
not durable.

## Prepare and verify

From the repository root:

```sh
clients/java/prepare.sh
cd workbench
npx tsx --test test/java-publication-*.test.ts
```

Preparation compiles this module and its test probes and downloads its pinned
Jackson dependency. It does not build ZooGlass. The service tests require the
existing Workbench dependencies and a separately prepared ZooGlass JAR; see
[contributor setup](../../CONTRIBUTING.md#tests-and-bug-fixes).
Tests check the prepared source/class/dependency inventory and fail if it is stale.
They never compile Java or launch Maven. SHA-256 records detect accidental stale
preparation, not malicious changes to the checkout.

The tests cover strict JSON and receipt contracts, bounded hostile sockets,
interrupted delivery, real protected memory/SQLite ingress, retained duplicate
receipts after restart and an observed commit whose reply is deliberately lost.
An independent snapshot check verifies that `9007199254740993` survives publication
without rounding. Kafka journal recovery remains separate adapter work.

## Source map

```mermaid
flowchart LR
    caller["Adapter / application"] -->|"original bytes"| prepared["PreparedPublication.java"]
    prepared -->|"strict bounded grammar"| json["JsonSupport.java"]
    caller -->|"one delivery episode"| producer["Producer.java"]
    settings["ProducerSettings.java"] -->|"endpoint and bounds"| producer
    producer -->|"attempt lifetime"| attempt["WebSocketAttempt.java"]
    attempt -->|"raw correlated receipt"| parser["ReceiptParser.java"]
    parser -->|"strict bounded grammar"| json
    parser -->|"immutable evidence"| receipt["Receipt.java"]
    producer -->|"receipt or unresolved"| result["DeliveryResult.java"]
    receipt -->|"durability and required fields"| caller
```
