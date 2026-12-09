# Registering views in an embedded runtime

Status: design accepted in PR #305, 9 December 2026. Internal preparation was delivered in PR #306. The public API was delivered in PR #307.
[Final qualification evidence](../../zooglass/embedded/registration-qualification.md)
is recorded in PR #308; release remains a separate step. This API is not included
in embedded 0.1.2.
Extends the [embedded runtime](embedded-jvm-runtime.md) using the existing shared
[view registration contract](../../zooglass/docs/sqlite-storage.md).

## Purpose and scope

An application can add a view definition after opening ZooGlass, then subscribe
and publish inputs for it. For example, it can introduce a new order summary over
already configured payment and fulfilment sources without closing existing readers.

Registration adds one named definition, including its field policies and entity
mapping. It uses the sources, epochs, progress settings, storage and delivery limits
established at startup. Memory and exclusively owned local SQLite are supported.
All field policies already admitted by the embedded profile remain available,
including progress, facts and receipt-age freshness.

Existing definitions remain immutable. Changing or removing a view, adding sources,
changing existing entity mappings, PostgreSQL/HA and protected access are separate
extensions. Registering a definition is distinct from creating an entity instance:
existing mappings continue to determine which publications populate which entities.
There is no backfill from retained publications or other views.

## Public API

```java
ViewRegistrationResult registerView(String definitionJson);

public enum ViewRegistrationResult {
    REGISTERED, UNCHANGED, CONFLICT
}
```

The enum belongs to `io.zooglass.embedded`; no internal configuration, storage or
JSON-library type becomes public. The input is one expanded view object, using the
existing service registration grammar, not a full configuration or authoring template.

| Outcome      | Meaning                                                                                                                       |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------- |
| `REGISTERED` | A new definition is installed. SQLite has committed its configuration before this result; memory makes no durability promise. |
| `UNCHANGED`  | The same validated definition already exists. No registration mutation, state replay or synthetic update occurs.              |
| `CONFLICT`   | This ID belongs to a different valid definition. Nothing changes; choose another ID or correct the application configuration. |

Equality uses the shared parsed, validated `RuntimeConfiguration.View` value after
its existing normalization. JSON whitespace, object-key order and normalized defaults
are irrelevant. Multi-input order and required-field names follow the existing canonical sorting;
source-priority order remains significant.
This is structural equality, not an attempt to prove equivalent behaviour between
arbitrary configurations. Tests pin normalization and meaningful differences.

Validate the whole definition against the current fixed sources even when the ID
already exists. Invalid JSON, null, invalid references and unsupported settings throw
`EmbeddedConfigurationException` with sanitized code/path/reason and no raw input or
parser cause. Paths refer to the submitted view object. Such failures leave the owner
usable. Reuse the existing parser and validators; diagnostics must not introduce a
second grammar.

Admission checks happen first under the coordinator monitor. Closed/closing owners throw
`RuntimeClosedException`; failed owners throw `RuntimeUnavailableException`, even
for malformed input. Unexpected failures after admission terminate the owner and its
subscriptions through the existing failure path. Fatal `Error` values are recorded
and rethrown, consistent with the other embedded operations. A failure may follow
a durable commit: it is not proof that registration was rolled back.

There is no publication receipt/version for this operation. Registration neither
consumes a publication sequence nor refreshes receipt age. Existing duplicate-input
rules remain: replaying an old publication will not fill the new view. Applications
must supply new publications when they need it populated.

## SQLite restart and uncertain outcomes

Keep the existing caller-managed startup configuration contract. A restarted owner
must receive a compatible expanded configuration containing every persisted view.
Opening the original configuration after adding a durable definition is rejected.
This extension does not silently load a view catalogue from the database or provide
a new discovery/export API.

For a recoverable application workflow:

1. Serialize configuration changes in the host application. Retain the last compatible
   startup catalogue and durably record the intended addition separately. Validate
   the combined expanded document with existing configuration tooling before calling
   `registerView`; do not overwrite a known definition with an unaccepted replacement.
2. Register the added view. On `REGISTERED` or `UNCHANGED`, durably reconcile the intent
   into the authoritative catalogue before clearing that intent. The application can
   then open a subscription and publish new inputs. Invalid input or `CONFLICT` leaves
   the compatible catalogue intact; mark the rejected intent for correction instead
   of blindly replaying it during startup.
3. On an uncertain runtime failure or process death with pending intent, close any
   failed owner and reopen with the compatible catalogue plus the validated addition.
   Retry the same registration; an identical installed definition returns `UNCHANGED`.
   Retain the normal publication identities/checkpoints separately.

Saving application configuration and committing ZooGlass are not one transaction.
If the process stops after step 1 but before registration commits, reopening with
the expanded document can install the intended addition during startup. Pending
intent must remain available until catalogue promotion is durable; this also covers
a crash after registration succeeded but before the application saved that success. This is
explicit desired-state recovery, not evidence that the earlier call succeeded.
The addition still has no backfill. If another previously registered definition is
missing or different, startup refuses the configuration rather than discarding it.

Callers wanting this workflow must retain the complete authoritative desired
configuration, including all concurrent additions; serializing individual API calls
inside ZooGlass cannot prevent lost updates in an application's configuration file.
An invalid or conflicting desired document must be repaired before reopening. A
caller that cannot maintain this catalogue should retain static startup views for now.

Inputs acknowledged before the new definition is installed do not populate it. If
an application requires a precise cutover, it must pause or serialize the affected
ingress until registration or recovery finishes, retaining inputs for later delivery.
Saving intent alone does not close that gap; ordinary no-backfill and duplicate
semantics still apply. This library does not coordinate application ingress for it.

## Runtime ownership and implementation boundary

Reuse `ViewCoordinator` registration and its shared binding, validation and storage
implementation. Preserve the standalone endpoint: new definitions return HTTP 201;
any valid existing ID still returns HTTP 409, including an identical definition.
The richer internal result supports the embedded enum without changing that endpoint.

Registration has two internal stages under the same coordinator monitor:

- **Admission:** parse/validate, compare existing definitions and prepare the new
  configuration/binding. Expected invalid and conflict outcomes cause no mutation.
- **Installation:** acquire any newly required resources, persist configuration,
  install binding and policy state, and activate freshness. Unexpected failure now
  follows the owner's failure contract rather than being converted to invalid input.

The boundary is internal and cannot escape as a prepared command for later use.
Do not release the monitor between validation and installation. Do not infer whether
an exception is safe from its Java class after a storage operation has begun.
Preserve the live binding map used by freshness and retirement components.

Replace the embedded owner's fixed nullable alarm driver with an owned lazy holder.
An initially untimed runtime must be able to acquire its first driver when a timed
view is registered. An untimed runtime that never needs alarms acquires no worker.
Keep construction coordination for restored deadlines, background failure reporting,
single ownership and idempotent cleanup. Join workers outside the coordinator lock
with the existing bounded shutdown behaviour. If first-use allocation or later
installation fails, stop admission and close every acquired resource on owner cleanup;
partially initialized ownership must not leak a worker or store.

Storage continues to commit before installing the new live configuration. Failure
after commit but before all installation completes makes the owner unavailable and
requires reopening; never try to continue with partially installed policy state.
The preparation refactor must preserve existing service, memory and SQLite behaviour.

## Subscriptions and concurrency

Registration, publication, subscription opening and close serialize on the existing
coordinator boundary. Two same-ID requests yield one `REGISTERED` and then either
`UNCHANGED` or `CONFLICT` according to their definitions. No publication can observe
half-installed bindings.

Unknown-view subscription opening still fails immediately; there is no waiting
subscription or wildcard catalogue subscription. After registration, opening a
subscription atomically captures its baseline and attaches its listener. Registration creates no contributions or backfill. Baseline status can immediately
reflect retained source progress; subsequent progress and fact-retirement controls
follow their existing contracts and can change metadata or retained view state before
a data publication. Existing source watermarks and identity-retention floors also
continue to govern admission for the new view. Registration itself does not broadcast
a view update. Existing handles retain their
queue order and capacity, and continue independently of the new definition. A runtime
failure terminates them normally; invalid or conflicting registration does not.

## Limits and operational expectations

This is a trusted configuration operation, not an unbounded per-request view factory.
Use the existing strict parser, configuration validation and resource limits; no new
claim of a view-count quota is made. The host owns catalogue admission and bounds.
Definitions accumulate because removal is outside scope. Applications should use
entity mapping for per-entity state instead of allocating a definition per entity.

SQLite registration currently rereads and validates retained state while holding the
coordinator monitor. Include a bounded latency observation at two retained-state
sizes during qualification, report workload/machine details and concurrent publication
stall, and document the intended occasional-registration operating pattern. This is
not a throughput guarantee or authority for a storage redesign. If observed pauses
make the intended workflow impractical, revise the scope before acceptance.

## Verification and delivery

| Slice         | Deliverable and gate                                                                                                                                                                  |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Design        | Reviewed API, outcome/restart contract, resource ownership and finite acceptance scope.                                                                                               |
| Preparation   | Lazy alarm ownership and explicit shared admission/installation boundary; current public service/embedded behaviour preserved. Split into two PRs only if it improves review clarity. |
| Embedded API  | Enum and `registerView`, sanitized diagnostics, focused memory/SQLite tests, Javadoc and affected source maps.                                                                        |
| Qualification | Ordinary consumer, service parity, recovery/concurrency tests, cost observation and supported-profile documentation.                                                                  |

Acceptance must cover:

- New/identical/conflicting requests; malformed bodies even for existing IDs;
  unknown sources; meaningful priority differences and normalized equality.
- Registration after close/failure; invalid/conflicting requests leave publications
  and existing handles usable; unsupported profiles remain refused.
- Initially empty/untimed owners adding first timed and fact views; expiry reaches
  a subscription without another read/publication; timers close without leaks.
- No backfill, retained duplicate inputs, existing-view isolation, progress/fact
  interactions and subscription baseline/update ordering in memory and SQLite.
  Register against sources with existing watermarks and identity-retention floors;
  verify inherited baseline status and subsequent input/control admission.
- Controlled registration/publication/subscription/close races with observable
  ordering, not timing sleeps as the test oracle.
- SQLite rollback and process death around commit/installation; original startup
  document refusal, expanded-document recovery and same-definition retry. Include
  desired-config-saved but registration-not-committed recovery explicitly.
- Injected allocation, persistence, installation/scheduling and cleanup failures;
  expected admission refusal remains distinct from uncertain processing outcomes.
- An ordinary separately compiled consumer using public types only, shared-service
  behaviour parity, artifact API checks and compatibility with the released baseline.

Use prepared artifacts for tests; preparation is an explicit separate step. This
work does not extend the deterministic timeline's admitted command set. Existing
static timeline/service contracts must remain intact where shared code changes.
Publishing a new library version or updating the live website is separate from
merging the implementation. Until then, installation guidance stays on the released API.
