# Advance progress and manage facts

Publications describe source changes. Controls make additional explicit statements:
that a source has passed a sequence boundary or that old facts can be retired.
Their retry semantics differ from each other and from publication receipts.

## Advance a source watermark

Configure `progress.mode: contiguousSequence` only when each original entity has
its own contiguous sequence contract. A broker-wide offset interleaved across entities
does not establish that contract. Then advance a stream using its original identity:

```java
var progress = runtime.advanceProgress("""
    {"sourceId":"orders","epoch":"example-1",
     "sourceEntityId":"order-42","throughSequence":10}
    """);
```

This promises that no new publications through sequence 10 will arrive. It confirms
gaps; it does not invent the missing data or declare the business order complete.
Inspect snapshot `status.inputs` for missing ranges, completeness and violations.
Use the [source progress reference](source-progress.md) for range limits and
late-input policies.

Memory returns `applied`; SQLite returns `committed`. Repeating the latest equal
boundary returns `duplicate` with its original control version. A lower boundary
is rejected; historical control receipts are not retained. A watermark consumes no
data sequence and does not advance the publication identity floor or refresh receipt
age. It may allocate a stream within the configured capacity.

Malformed controls return `rejected/invalidProgress`. Processing failure throws
`RuntimeUnavailableException` and may have committed. Recover the runtime and retry
the same boundary before advancing further. A previously untracked source cannot
be converted into a tracked source by simply changing an existing SQLite contract.

## Correct, withdraw and retire facts

Use `publish` with fact metadata for `activeFacts` or `sumActiveFacts` fields.
A birth sequence identifies a fact; revisions update it, and retractions withdraw
it. Retractions retain tombstones and consume capacity. Exact numeric sums are
recomputed from the retained active contributions. The [fact reference](fact-collections.md)
defines field policy, envelopes, revision ordering and capacity.

Retire old births using the canonical view entity and the configured fact fields:

```java
var retirement = runtime.retireFacts("""
    {"viewId":"sales-summary","entityId":"shop-1",
     "fields":["items","total"],"minimumBirthSequence":41}
    """);
```

This example requires those fact fields in the configuration; it is not a control
for the quick start's ordinary order/payment fields. The fields must share their
source and entity mapping. Retirement removes births below 41 together, including
active facts and tombstones, and recalculates projections. It affects only this view.

An advancing control returns `applied` or `committed`, new floors and a new version.
Equal floors return `unchanged` at the current version, not a saved original version.
Lower floors reject the whole control. Retirement neither advances source progress
nor refreshes receipt age. Retrying an old publication retains its original receipt
without restoring retired facts.

Malformed controls return `invalidFactRetirement`. On processing failure, recover
and retry the same control, accepting the current-state `unchanged` result if it
already took effect. A later retirement can make an older control backwards. The
[facts walkthrough](../../../../examples/embedded-facts/README.md) demonstrates revisions,
retirement, reclaimed capacity and separate-process recovery.

