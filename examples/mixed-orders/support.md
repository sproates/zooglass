# Supported profile and evidence

This example combines two bounded adapters. It does not extend either broker's
support profile or create an atomic transaction across them.

| Area                         | Supported behaviour                                                                                                                            | Evidence                                                                                                                                                                   |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Kafka input                  | Fixed dedicated partitions, entity key, offset-derived publication sequence, required durable receipt before group checkpoint                  | Kafka adapter contracts, real-service checkpoint and identity tests; three-source Kafka example                                                                            |
| RabbitMQ input               | Dedicated quorum queue, producer entity/revision, persistent messages, sole owner, individual acknowledgements after required durable evidence | RabbitMQ mapper/journal contracts, admission tests and real-service recovery suite                                                                                         |
| Mixed view                   | Separate order/payment contributions, partial and ready status, receipt-age payment freshness                                                  | `mixed-orders.test.ts`: actual Kafka and RabbitMQ adapters, protected viewer snapshots and independent expected source sequences                                           |
| Independent recovery         | Each path can advance while the other has an unresolved committed receipt; same-store service restart preserves evidence                       | Mixed test kills each adapter at an observed receipt boundary, checks the other source, then verifies saved bytes and duplicate receipts                                   |
| RabbitMQ producer duplicates | New broker message with already-resolved identical identity/content drains without another publication                                         | `rabbitmq-acceptance.test.ts`: confirmed new publish after an empty queue; unchanged journal, sends and view version                                                       |
| RabbitMQ older revisions     | Inclusive retained floor can commit without replacing a newer value; an unseen revision below it is held                                       | Acceptance test uses revisions 20, 11 and 10 with a ten-value target identity window; actual receipt, viewer and queue observations                                        |
| Target-only rollback         | Ordinary automatic recovery from a newer resolved journal and empty RabbitMQ queue does not restore acknowledged effects to an older target    | Acceptance test observes the older view and newer journal, refuses a mismatched continuity declaration, and restores a hash-verified current target while fenced           |
| Required evidence            | Memory-only and missing-required-field receipts cannot authorise an acknowledgement                                                            | Real-service recovery tests. Rejected target-field assessment also has journal component tests; the live retention rejection is publication-level                          |
| Bounds                       | Finite journal rows/bytes/streams, exact body/header limits, one delivery under blocked publication                                            | Real SQLite quota/full-disk component tests plus real broker body/header and 96 MiB backlog/64 MiB heap qualification. Quota tests are not a live broker-capacity campaign |
| Broker lifecycle             | Captured-channel tokens, cancellation invalidation and local monotonic delivery-age checks                                                     | Session contracts and actual broker cancellation, reused tags, fresh timeout and reused-queue local expiry with original-body recovery                                     |
| Admission/security           | Pinned broker/client profile, TLS verification, bounded management reads and unsafe-policy refusal                                             | Real TLS/ACL/policy tests; separate API probe covers binding coverage, unroutable input and existing application queues                                                    |

The selected versions are Kafka 4.2.2 and RabbitMQ 4.4.1 with AMQP Java client 5.38.0.
See their [Kafka qualification](../../docs/design/integrations/kafka-client-qualification.md)
and [RabbitMQ qualification](../../docs/design/integrations/rabbitmq-client-qualification.md)
for dated dependency checks, JVM mitigation and exact policy. Tests run local
single-node Linux brokers in Docker; this is not broker HA certification.

Queue/target continuity is an operator assertion. The adapter cannot discover a
purge, an old restored target or a copied journal merely from matching names and
addresses. A declared mismatch is refused; a falsely reconfirmed declaration is
not automatically detectable. The rollback witness does not establish a general
backup/restore recipe for multiple sources.

There is no cross-broker total order, shared transaction, queue rewind, automatic
journal compaction, distributed adapter failover, schema registry integration or
downstream Kafka/RabbitMQ output. Publication sequence and producer revision are
technical identities, not evidence of a globally ordered business transaction.
