# Facts, corrections and retirement in the embedded runtime

Status: accepted in PR #287; core API delivered in PR #288.
Recovery/interactions qualification was delivered in PR #289. The
[ordinary consumer](../../examples/embedded-facts/README.md) and service-parity
qualification are implemented, pending merge. See the [embedded design](embedded-jvm-runtime.md)
and [fact contract](../../zooglass/docs/fact-collections.md).

## What an application needs

An app should be able to correct or withdraw a retained fact, read the resulting
collection or total, and reclaim capacity when old births are no longer needed.
It must retain the same outcomes when using ZooGlass in-process as when using the
standalone service. Embedding changes lifecycle ownership, not revision semantics.

Use the existing `publish(String)` method for fact envelopes. Admit `activeFacts`
and `sumActiveFacts` fields with `latestFactRevision` or `firstFact`, under the
shared configuration validator. Add one control method for retirement. Keep the
implementation in the existing fact strategies, parser, coordinator and storage.

This profile supports both untracked and contiguous-sequence sources. Facts do not
require a watermark to exist or to be retired. The already delivered progress API
is needed only when the configuration selects tracked sources and their policies.
Each fact field still has one source/input; a sum is over that field's active facts,
not an aggregate over unrelated source sequences.

## API and immutable outcomes

Add this method to `io.zooglass.embedded.EmbeddedRuntime`:

```java
FactRetirementReceipt retireFacts(String controlJson);
```

The control uses the existing `/facts/retire` grammar:

```json
{"viewId":"match","entityId":"game","fields":["goals","score"],"minimumBirthSequence":41}
```

The entity is the view's canonical entity ID, not necessarily the original source
key. Fields must be nonempty, unique names resolving to fact fields of the same
source and mapping. A control spans one view. `minimumBirthSequence` is an inclusive
retention floor: records with births strictly below it are removed.

Use `FactRetirement.parse` through the existing package-local owner bridge. Preserve
strict duplicate-key/trailing-token checks, valid Unicode identifiers, exact integer
bounds 1–9007199254740991 and sorted field names. Do not expose the internal control
type, add a second parser or provide a constructor path bypassing validation.

The new public JDK-only value mirrors the service outcome:

```java
public record FactRetirementReceipt(
    String kind, String status, String reason, Control control, Long version,
    Map<String, Long> floors, List<String> changedViews) {
    public record Control(String viewId, String entityId,
                          List<String> fields, long minimumBirthSequence) {}
}
```

Copy maps and lists defensively, including `Control.fields`; retain the parser's
canonical field order when converting results. Map iteration order is not a
contract. `kind` is `factRetirement`. Valid controls return detached public values;
no Jackson node, mutable runtime collection or internal type enters the API.

| Outcome | Required meaning |
| --- | --- |
| Advancing floor | `applied` in memory or `committed` in SQLite; null reason, canonical control, new version, resulting requested-field floors and changed views. Unlike publication receipts, the reason is not the storage name. |
| All requested floors already equal | `unchanged`, null reason, current runtime version and floors, no changed views. No historical control receipt is retained. |
| Parsed rejection | `rejected`, shared reason, canonical control and current runtime version; empty floors and changed views. |
| Malformed text, including null | `rejected/invalidFactRetirement`, null control and version; empty floors and changed views. |

Preserve shared rejection reasons such as `unknownView`, `unknownFactField`,
`incompatibleFactFields`, `unknownEntityMapping`, `backwardsFactFloor`, `streamLimit`,
`pendingViewLimit` and numeric projection failures. If any requested field would
move backwards, reject the whole control. Some equal floors and some advancing
floors may succeed together atomically.

OPEN/FAILED/CLOSED admission is checked before parsing. Processing or storage
failure uses the existing `RuntimeUnavailableException` and fails the owner,
terminating subscriptions; it does not fabricate a transport-level
`failed/processingFailure` receipt. The commit outcome may be unknown. Close/reopen
and retry the same control; an equal floor is then `unchanged` at the current version.
A later retirement can make an older retry backwards, which is not proof that the
earlier attempt committed. Ordinary input/policy rejections leave the owner usable.

## Publication and retirement semantics

The existing publication parser already recognises fact metadata. A fact create
has birth equal to publication sequence and revision 1. Revise/retract use a later
publication sequence and revision at least 2; retract has an empty payload. The
normal `PublicationReceipt` retains every target and field result, including partial
acceptance across first-fact and latest-revision views. No separate fact-publish API
or new identity scheme is proposed.

Preserve the distinction between a whole-publication failure, such as `unknownFact`,
`factLimit`, `factTypeMismatch` or invalid numeric contribution, and an admitted
publication with rejected targets. Whole-publication rejection installs no staged
change and consumes neither identity nor progress. A correction before its create
can therefore be retried unchanged once the create exists. An admitted obsolete or
conflicting revision still participates in source progress. A duplicate returns
its recorded outcomes even if a later retirement removed the underlying fact.

`latestFactRevision` follows corrections, retracts and higher revisions restoring a
withdrawn fact. `firstFact` preserves its first accepted create. Retractions retain
tombstones and do not free capacity. Retirement removes both active records and
tombstones below the floor, recalculates collections/totals and advances all named
floors in the same commit. Numeric bounds and exact arithmetic remain shared;
removing an offsetting negative contribution can overflow a sum and must roll the
whole retirement back. No ad hoc floating-point calculation belongs in the facade.

After an accepted create, an empty active collection or zero sum remains present
and can satisfy required contributions. Retirement before a create reserves the
floor without inventing field presence or source observation. It uses existing
stream/pending capacity bounds and does not mark other views of that source as
observed. Different views retain independent floors and revision state.

Retirement does not advance source progress, the data identity floor or receipt
age. Late policies compare a correction's publication sequence with a watermark,
not its birth. Valid retirement calls perform due freshness expiry first, including
unchanged and rejected controls. Thus a rejected control can coincide with expiry
changes; its changed-view list describes the control itself. Malformed controls
never enter reconciliation. Retained original receipts do not resurrect retired
facts; new deliveries below the floor receive the shared rejection.

## Lifecycle, packaging and recovery

`EmbeddedRuntimeOwner.retireFacts` follows the existing publication/progress path:
check admission, parse, call `ViewCoordinator.retire`, convert through
`EmbeddedValues`, and handle processing failure under the coordinator monitor.
No user callbacks or extra executors are introduced. Fact/status changes use the
existing bounded pull subscription path and its overflow/failure rules.

Remove only the embedded fact-profile exclusion once the matching control and
essential tests are present. Keep Java25, static expanded configuration, one trusted
owner, memory/exclusive local SQLite and disconnect-on-overflow delivery. Protected
stores, PostgreSQL/HA, dynamic views, callbacks and other deferred profiles remain
excluded. Update the audited class inventory and verify plain-artifact consumption;
shared production class bytes must still match the service/runtime JARs.

Use the existing fact-enabled SQLite schema and recovery validation. No new schema
or migration algorithm is proposed. Existing compatible schema migration rules
apply; this is not permission to alter immutable source contracts in a stored DB.
Corrupt or incompatible fact state must prevent opening, with ownership and timers
released. Startup validates/recomputes retained projections before exposing state.
Application transactions remain separate from ZooGlass commits.

## Three implementation slices and completion evidence

Plan three implementation PRs after design acceptance. The first provides a usable
API and essential contracts. The second qualifies adverse storage and strategy
interactions. The third makes the feature independently consumable and documents
the finite evidence. These are bounded deliveries, not an open-ended parity project.

| Slice | Scope and acceptance |
| --- | --- |
| 1. API and core contracts | Public retirement receipt/control, shared profile admission and lifecycle conversion; memory/SQLite create/revise/retract/restore, first-fact contrast, exact sums, basic reopen, malformed/canonical controls, equal/backwards/mixed floors, partial-target receipts, capacity reclamation and plain-artifact closure. Include failure admission and subscription terminal behaviour with the new control. |
| 2. Recovery and interactions | Unknown-fact retry after create; atomic multi-field retirement and numeric-overflow rollback; mapped entities, required contributions and retirement-before-observation; progress/freshness ordering; bounded subscription delivery, overflow and close races; corrupt/incompatible recovery cleanup; before/after-commit process-death evidence and retry through the embedded facade. |
| 3. Consumer and final qualification | Ordinary Java example with its own POM using the audited artifact, separate-JVM orderly reopen before retries, actual `/events` and `/facts/retire` service parity in memory/SQLite against independent expectations, readable guide and finite support matrix. |

Use the existing test-only storage crash boundary machinery where possible. Add a
small child process that opens the public embedded API and invokes the operation;
arm a test-only before/after-commit boundary and kill the child without a returned
receipt. On recovery inspect state before retry. For retraction, the retry is
committed before the commit boundary or duplicate after it. For retirement it is
committed or unchanged respectively, with atomic fields/floors checked. No crash
switch or test driver may enter the plain artifact. If the existing seam cannot
support this bounded proof, revisit the test design rather than silently relabelling
orderly close/reopen as crash evidence.

Use literal expected receipts, exact decimal totals, field counts and public status.
For parity, compare those expectations with each runtime, then compare full public
snapshots. Share input fixtures only; do not derive expected answers from recordings.
Include malformed nullability, canonical field order, immutable result collections,
invalid numeric limits, same-revision conflicts, retained duplicate after retirement,
and a non-fact configuration that still rejects facts as before.

The walkthrough can use corrected match scores: create two goals, correct one,
withdraw and restore it, then retire an old birth across the list and score fields.
Show first-fact policy in a separate view and explain its different target outcomes.
Use a separate bounded case for capacity reclamation. A completed score is a view
of retained facts, not proof of an unlimited audit history or business approval.

Tests run against explicitly prepared JARs/classes and never trigger service builds.
Run affected existing fact/progress/storage/lifecycle and prepared timeline checks;
do not substitute facade-only happy paths for shared-contract regressions. Update
usage/qualification guides, example, source map, README and roadmap as support lands.
Completion is all three slices accepted with the finite matrix backed by evidence.
Public artifact distribution and the remaining embedded extensions stay separate.
