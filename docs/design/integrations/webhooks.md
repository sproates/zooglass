# Integrating business application webhooks

Design proposal based on ZooGlass main `299348c`. No webhook receiver, provider
connector or combined failure test has been implemented. This category builds on
the [application-producer proposal](https://github.com/sproates/zooglass/blob/8e6a2b06c45a029b50249086a472172cff0aa52d/docs/design/integrations/application-producers.md).

A business application reports that an order or payment changed. An application-owned
HTTPS receiver authenticates the delivery and stores it in a durable inbox. A local
worker translates accepted work into ZooGlass publications. The inbox is essential:
an HTTP success means the receiver has accepted responsibility, not that ZooGlass
has already updated a view. The first recipe serves one trusted provider account
and one tenant in an isolated ZooGlass deployment. Bind its source, epoch and view
configuration to that account; bare order IDs must never combine different accounts.
Sharing a deployment across accounts requires a separate end-to-end namespace design.

## Decide what the callback means

| Profile | Supported meaning and prerequisites |
| --- | --- |
| Full immutable event with revision | Stable authenticated logical identity, entity and ordered positive revision across relevant event types. Map the revision to a ZooGlass sequence and use `latestBySequence`. |
| Full event with ID but no ordered revision | Can deduplicate that event, but cannot infer business order. Require an explicit arrival-observation policy or treat it as a fetch notification; do not label newest arrival as newest business state. |
| Notification requiring a fetch | The callback triggers an observation of current provider state. It cannot reconstruct every transition or the exact state when the notification was emitted. |
| No stable trustworthy identity | Cannot promise duplicate-safe event processing. Require a provider-specific identity/authentication solution or a clearly weaker contract. |

Provider behaviour varies. Stripe documents duplicates, non-guaranteed event order,
snapshot/thin events and signature verification over the original request body.
See [Stripe webhooks](https://docs.stripe.com/webhooks). GitHub documents a response
deadline and a stable delivery header on requested redelivery, but it does not
automatically retry failed deliveries. See [GitHub best practices](https://docs.github.com/en/webhooks/using-webhooks/best-practices-for-using-webhooks)
and [failed deliveries](https://docs.github.com/en/webhooks/using-webhooks/handling-failed-webhook-deliveries).
These are reference behaviours, not selected first providers.

## Receiver and durable acceptance

```mermaid
flowchart LR
    P[Provider] -->|HTTPS callback| R[Application receiver]
    R -->|Verified delivery transaction| I[Durable inbox]
    I -->|Pending work| W[Local worker]
    W -->|Optional authenticated current-state fetch| P
    W -->|Publication and receipt| Z[ZooGlass SQLite]
    Z -->|Snapshot and live view| V[Application consumer]
```

1. Apply request byte/time/concurrency limits before buffering. Verify the provider's
   signature using its supported library and the exact signed bytes; bind endpoint,
   provider account and tenant to configured credentials. Verify signed timestamp
   tolerance where the protocol supplies one. Do not invent freshness proof for a
   body-only signature. Support bounded secret rotation without disabling checks.
2. Validate authenticated type, schema and identity. Record which identity and routing
   fields the signature actually covers. An unsigned delivery header alone cannot
   prevent an attacker replaying valid content under another identifier. A provider
   recipe must establish a trustworthy deduplication key, for example an identity
   within signed content. The baseline requires local verification. A provider
   requiring an API lookup to authenticate identity needs a separate bounded
   pre-acceptance verification design; failed verification must leave it unaccepted.
   Deferred hydration below cannot retroactively authenticate an accepted callback.
   Without a locally verifiable key, this baseline is not admitted. Timestamps and payload hashes alone are not logical IDs.
3. Atomically insert inbox work keyed by provider/account/tenant/logical identity,
   retaining immutable event content, schema/mapping version and processing state.
   Enforce a unique key so concurrent redeliveries cannot both create work. A repeated
   identity must match the defined immutable content; exclude attempt-specific
   signature/timestamp metadata from that comparison. Conflicts are quarantined,
   not silently treated as duplicates. Keep the original accepted bytes and processing
   outcome unchanged; retain the conflicting attempt separately for investigation.
4. Return the provider's success response only after the inbox commit, including
   for a verified matching duplicate already retained. This acknowledges durable
   acceptance, even if processing is pending or blocked. Don't wait for ZooGlass or
   a provider API fetch inside the HTTP deadline. Failed storage/full inbox returns
   the provider's appropriate non-success result; no durable-acceptance claim is made.

Keep the receiver publicly reachable only on its intended HTTPS endpoint. It must
not expose ZooGlass's operator interface. The worker runs beside the loopback
operator listener and accesses the inbox through application-controlled authenticated
storage. Use separate webhook, provider API and operator credentials, tenant-scoped
records and authorised operator recovery actions. See [protected deployment](../../../zooglass/docs/protected-deployment.md).

If inbox commit succeeds but the HTTP response is lost, redelivery finds the same
row. That committed row proceeds through the worker even if the provider never
retries; a lost success response does not lose accepted work. A callback missed
before inbox commit is different: provider retry or an external recovery mechanism
must recover it. Document available delivery-history/redelivery APIs, their scope
and retention, or a reconciliation scan of current state. No such mechanism means
possible undetected loss; HTTP error responses do not guarantee another attempt.

## Publishing immutable events

For a revision-bearing order event, use source `orders-webhook`, a configured epoch,
order ID as entity, and producer revision as publication sequence across all types
in the stream. Revisions must be integers from 1 to 9007199254740991. Configure
`order-status.order` with `latestBySequence` and untracked progress unless the
provider explicitly guarantees contiguous per-entity revisions. Separate logical
IDs may still describe the same business change; deduplication policy must explain
that distinction rather than claiming ID equality captures all duplicates.

Persist the exact envelope and expected target/field policy before send. A single
worker sends one publication at a time and stops on an unresolved outcome. Retries
reuse the envelope; they never refetch or allocate a fresh sequence. Require a
correlated `committed/sqlite` or `duplicate/alreadyCommitted` and acceptance of the
required view/entity/field. Missing or legacy-null outcome evidence is unresolved.
Record the receipt and resolved inbox status together. See [publication semantics](../../../zooglass/docs/publications.md).

If ZooGlass commits but the worker loses the receipt, reset the connection and resend
the retained bytes. A crash before inbox resolution follows the same path. Admitted
publications with rejected targets retain their original outcomes on retry; stop
for repair rather than claiming success. Late older revisions may be accepted
without changing the selected value. `outsideRetention` requires reconciliation,
not relabelling the event. A storage rollback or replacement breaks the assumed
shared delivery history and requires an explicit recovery decision.

## Fetch notifications observe current state

Use one serial worker for the first recipe. For a new trusted notification, perform
a bounded authenticated GET against a configured provider endpoint, deriving the
resource key from validated data. Bind credentials to the same configured provider
account/tenant, and verify returned resource identity matches the requested entity
before assignment. Never follow arbitrary callback-supplied URLs or
redirect credentials to another host. Apply response byte/time limits and provider
rate limits. A 404 means deletion only if the provider contract distinguishes it
from unavailable, unauthorised or eventually visible data.

If the API supplies a stable ordered resource revision, use and verify that contract.
An opaque ETag may detect equality but is not a sortable business sequence. Without
an ordered revision, the profile promises serial observations only: persist the
fetched response, local per-entity counter and complete publication atomically.
The counter orders observations, not source changes; a stale API response can still
look newer. Consumers must accept that weaker meaning or the profile is unsuitable.

A crash before response persistence may fetch newer state on retry because no
publication was assigned. After assignment, retries use exactly the persisted
response/envelope, even if the provider has changed again. A later reconciliation
fetch is a new observation with its own durable ID, not a retry of the old one.
Retain counters across object deletion/recreation and stop at numerical exhaustion.
Don't coalesce notifications in the baseline: that would require an explicit rule
for which accepted work each observation resolves.

## Bounds, freshness and operator recovery

Bound inbox rows/bytes, pending age, payload size, retry duration and fetch concurrency.
When full, reject new intake; preserve already accepted work. Expired retry budgets
leave work unresolved and alert. The baseline globally blocks publication behind
one unresolved row; a per-entity scheduler is a separate support candidate.
Only one worker may own dispatch. Quiesce it before replacement; automatic competing
workers require a claim/fencing design.

Accepted-but-unprocessed work is owned by the inbox even after the provider forgets
it. Retain unresolved rows; define a demonstrable replay horizon for resolved
identity evidence. A signed delivery timestamp may be refreshed on redelivery, so
it is not necessarily the age of the logical event. If old/new events cannot be
distinguished after pruning, retain recognition evidence or stop at capacity;
finite retention cannot promise indefinite deduplication. Scope manual replay to
existing identities and reject changed content. An intentional rebuild is separate.

Deletion is an explicit application representation such as `present: false`, not
implicit removal of a ZooGlass entity. Event schema changes require a versioned
mapping and leave pending bytes unchanged. Lifetime source/entity count remains
bounded by `maxStreams`; completed inbox rows and delete markers do not free it.
Receipt-age freshness means arrival at ZooGlass, not provider event age. Repeated
fetch observations can keep receipt age recent while underlying data is unchanged;
label observation time and business event time separately.

Log identities, states and backlog without secrets or payloads. Provide separate
counts for accepted, pending, unresolved and delivered work. A green receiver HTTP
metric alone does not establish healthy view delivery. Business side effects such
as charging or fulfilling orders remain outside this view integration.

## What ZooGlass could supply

A receiver example could provide durable acceptance, provider signature validation,
account binding and conflict handling using the provider's maintained verification
library. A reusable publication client would cover retained bytes, receipt correlation
and explicit target policy. A provider translator would own event/revision mappings
and authenticated fetch behaviour. A recovery recipe would join delivery-history
checks with current-state reconciliation and make their different guarantees clear.

These components solve different problems. The inbox moves responsibility to our
application before ZooGlass succeeds, unlike a connector that acknowledges upstream
only after publication. Its storage, backup and operational burden must be part of
the proposed support. Compare one revision-bearing event example and one notification
example with the other categories before selecting a provider or implementation.
No generic webhook payload-to-view adapter can supply missing identity or ordering.

## Evidence for a verified guide

Use a prepared ZooGlass JAR and signed provider fixtures plus the selected provider's
sandbox/delivery tooling where available. Independently assert HTTP outcomes, inbox
rows, publication identities, receipts and views. Test invalid signatures, modified
signed bytes, unsigned identity substitution, tenant/account mismatch, two accounts
reusing the same order ID (reject the foreign account), mismatched fetched resource,
concurrent duplicates,
secret rotation, conflicting content, storage failure, full inbox, lost HTTP response,
committed work proceeding without provider retry, a callback missed before commit,
lost ZooGlass receipt, crash before/after response assignment,
out-of-order revisions, rate limits, stale reads, ambiguous 404, changed schema,
replay beyond the declared horizon and blocked accepted work.

Check that no HTTP success precedes durable acceptance and no publication retry
changes identity/content. Verify the public receiver cannot expose the operator
listener. Test reconciliation as sampled recovery, not proof that every transition
was recovered. These combined tests and concrete provider limits remain future work.
