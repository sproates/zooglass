# Progress controls in the embedded runtime

Status: design accepted in PR #284; API delivered in PR #285.
The final [consumer and qualification](../../examples/embedded-progress/README.md)
slice was delivered in PR #286.
Extension to the [accepted embedded design](embedded-jvm-runtime.md).
The initial library is delivered through PR #283. Tracked-source API support is delivered; the final finite consumer/parity evidence
is recorded in the [qualification report](../../zooglass/embedded/qualification.md).

## Why extend the API?

An embedded app can publish values but cannot currently tell ZooGlass how far a
source has progressed. That prevents it from using the existing gap detection and
watermark policies. This extension gives the app the same controls as the service's
`/progress` endpoint, using the same parser, strategies and persistence path.

A watermark says that no new publications through a sequence will arrive for one
source, epoch and original source entity. It does not say that missing data arrived,
that a business transaction is complete, or that all sources have finished. Only use
contiguous tracking when the source genuinely supplies a contiguous sequence per
entity. Feed-wide offsets interleaving entities do not meet that contract.

## Public API and result

Add one method to `io.zooglass.embedded.EmbeddedRuntime`:

```java
ProgressReceipt advanceProgress(String controlJson);
```

The text is the existing strict control envelope:

```json
{"sourceId":"fleet","epoch":"trip-1","sourceEntityId":"car-1","throughSequence":42}
```

Use `ProgressControl.parse` rather than introducing a builder or alternate parser.
Require exactly these four fields, nonblank valid Unicode identities and an integer
boundary from 1 through 9007199254740991. Duplicate keys, trailing tokens, unknown
fields, coercion, missing fields and malformed text return `rejected/invalidProgress`.
Null text follows the same malformed-input result as `publish(null)`; it is not a
request to inspect progress. Lifecycle checks precede parsing, so closed or failed
handles still throw their existing exceptions.

Add an immutable public record, with JDK types only:

```java
public record ProgressReceipt(
    String kind, String status, String reason,
    PublicationReceipt.Stream stream, Long throughSequence, Long version,
    List<String> changedViews) {}
```

Reuse the existing public stream value rather than introducing another identity
representation or renaming an existing API. Copy `changedViews` defensively. The
record mirrors `ProgressOutcome`: `kind` is `watermark`; malformed input has null
stream, boundary and version, with an empty changed-view list. A parsed rejection
retains its stream and boundary and the shared coordinator's current version.
A syntactically valid boundary below the configured `startSequence` returns
`invalidProgress` with that current version, unlike malformed input. Test both
cases explicitly. There are no per-target or per-field outcomes on a control receipt.

| Result | Contract |
| --- | --- |
| `applied/memory` | The advancing boundary was installed in memory. |
| `committed/sqlite` | The advancing boundary was committed before installation. |
| `duplicate/alreadyApplied` or `duplicate/alreadyCommitted` | The latest equal boundary returns its original advance version and no changed views. |
| `rejected` | Preserve shared reasons and versions, including `unknownSource`, `unknownEpoch`, `progressUntracked`, `backwardsWatermark`, `streamLimit` and `progressLimit`. |

Older boundaries are rejected, even if previously accepted; the runtime retains
only the latest watermark receipt. Retry rules for data publication identities
remain separate. `RuntimeUnavailableException` reports a processing/storage failure
with an uncertain outcome, rather than returning the service transport's synthetic
`failed/processingFailure` receipt. Close, reopen and retry the same boundary when
recovering; a later successful advance can make that retry a backwards rejection.
Do not infer acknowledgement of an earlier attempt from that rejection.

## Admission, ownership and existing behaviour

Allow `untracked` and `contiguousSequence` sources, including mixed configurations.
Keep the shared validator's bounds and policy compatibility checks. This admits
`rejectBehindWatermark` fields wherever the existing validator allows them; it does
not admit facts, retirement, dynamic views, coalescing, protected stores or HA.
Java25, static expanded configuration, trusted callers, memory/exclusive local
SQLite and bounded pull subscriptions remain unchanged.

`EmbeddedRuntimeOwner` checks OPEN, parses, calls `ViewCoordinator.advance` and
converts the result under the coordinator monitor, as it does for publication.
Add conversion to `EmbeddedValues`; keep progress logic in the existing strategy
modules. A processing failure marks the owner FAILED and terminates subscriptions;
ordinary rejected controls leave it usable. Preserve the existing Error handling.
No new scheduler, callback thread, storage schema or transaction boundary is needed.

Controls may create a stream and consume `maxStreams`, but consume no publication
sequence, add no field contribution and do not move the data identity floor. Source
identity stays scoped to the original entity when several sources map into one
view entity. Status changes can update snapshots and notify subscriptions even
when selected values are unchanged. An unchanged public snapshot produces no new
snapshot version or delivery merely because the runtime version advanced.

`advance` performs due freshness expiry before processing the control. Even a
rejected or duplicate valid control can therefore coincide with expiry changes;
its `changedViews` describes the control, not every effect of that call. Malformed
controls never enter the coordinator. Watermarks and retries do not refresh the
receipt age of a contribution. These ordering rules match the service.

A gap is provisional until a watermark confirms it. Receiving a missing event
before the watermark closes it normally. A newly admitted event behind the boundary
marks the source promise violated, while each field applies its own late policy.
Known retries are classified before progress and do not introduce another violation.
`completeThrough` requires every position from the configured start through the
watermark and an unbroken promise. Required-field publication readiness remains
independent of this sequence completeness.

Range limits reject the control or publication atomically, with no partial progress
or view installation; separately due expiry may already have occurred. SQLite
persists progress, latest watermark version and contract violations with state.
Compatible reopen retains these results. Existing immutable source contracts and
store compatibility rules apply; changing an untracked source into a tracked one
is not an automatic migration of an existing database.

The [source progress guide](../../zooglass/docs/source-progress.md) remains the
semantic reference. The embedded guide will explain the Java call and ownership
choices without duplicating that contract.

## Finite delivery and evidence

Plan two implementation PRs after this design. The first delivers a usable API
with its essential tests and guide. The second supplies the independently consumable
walkthrough and final qualification. Neither expands the other embedded exclusions.

| Delivery | Required evidence |
| --- | --- |
| API, profile and shared behaviour | Strict parser and nullable immutable receipts; mixed source admission and unchanged exclusions; gap closure, confirmed gaps and violated promises; latest-equal retry and backwards rejection; stream/range bounds with no partial state; control-only streams and unchanged data identity floor; mapped/multi-source status and both late policies. |
| Lifecycle and persistence, in the first PR | Control/publication/close ordering; failure closes admission and wakes blocked subscribers; SQLite commit/reopen duplicate version and violation recovery; rejected controls leave the owner usable; packaging admits the new public class without Spring or internal API leakage. |
| Ordinary consumer and qualification | Prepared plain-JAR consumer exercises public API; memory and SQLite outcomes/snapshots compared with independent literal expectations and actual service `/progress` and `/events`; separate-JVM SQLite retry; finite walkthrough and support matrix published. |

Exercise status-only subscription updates, duplicate controls without fresh expiry,
expiry before duplicate/rejected controls, and queue overflow/resubscription caused
by progress updates. Test invalid Unicode, exact numeric bounds and retained receipt
immutability. Use synchronisation for races, not timing guesses. Cover storage
failure at the control operation and the existing failure/close contracts around it.

The walkthrough uses start 40: receive 40 and 42, observe provisional 41, advance
through 42, observe confirmed 41, then send 41 and compare accepting/rejecting fields
and the violated promise. Use a separate entity to receive 40, 41 and 42 before its
watermark and demonstrate `completeThrough: 42`. Reopen SQLite and verify the latest
equal control returns the original version while a lower boundary is rejected.
Show independent sources explicitly; do not describe one stream's watermark as
whole-view completion.

Keep core strategy regressions and existing prepared timeline-host tests passing.
Tests consume explicitly prepared artifacts and never build the service. Update
the embedded guide, ordinary consumer proof, qualification report, source map,
README and roadmap when support lands. The programme ends when these two slices
are merged with passing checks and the finite support matrix matches the API.
Public distribution and other embedded extensions remain separate decisions.
