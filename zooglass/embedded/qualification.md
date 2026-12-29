# Embedded runtime qualification

This report covers the initial Java 25 embedded profile: one trusted owner,
expanded static configuration, untracked sources, non-fact fields, memory or
exclusive local SQLite, public reads and bounded pull subscriptions. The initial
adoption slice was delivered in PR #283. See the [usage guide](README.md) and
[accepted design](../../docs/design/embedded-jvm-runtime.md) for the full contract.

## What is checked

| Behaviour | Evidence | Boundary |
| --- | --- | --- |
| Ordinary application consumption | [Orders application](../../examples/embedded-orders/README.md), independently resolved POM and `test_order_application` in [verify.py](verify.py) | Application runs with only the plain artifact and audited libraries, without Spring or a service process. |
| Mapping, required contributions and partial targets | The example holds the summary until payment arrives, then commits an unmapped payment to its detail view while rejecting its summary target. | Explicit expected values, versions and every target outcome; an overall commit is not universal target success. |
| Overflow and resubscription | The example fills a two-item queue, observes `OVERFLOW`, opens a new handle and verifies the current version-two baseline. | Live snapshots, not event replay. |
| SQLite identity recovery | The example reopens SQLite and checks all three retained receipts; the packaging probe also commits and retries in separate JVMs. | Original versions/targets retained, no second application. No shared application transaction. |
| Service equivalence | [EmbeddedServiceParityTest](../src/test/java/io/zooglass/runtime/EmbeddedServiceParityTest.java) compares memory and SQLite receipts over actual WebSocket publication and public HTTP reads. | Same inputs and literal independent expectations; service starts from prepared classes. This is semantic equivalence, not throughput or network-failure qualification. |
| Autonomous freshness | [EmbeddedFreshnessQualificationTest](../src/test/java/io/zooglass/runtime/EmbeddedFreshnessQualificationTest.java) observes fresh then stale subscription snapshots using the production clock/scheduler, without another publication or snapshot read. | A bounded real-time test; no timing-performance claim. |
| Downtime and clock rollback | The same test reopens real SQLite with the existing injected clock seam, verifying stale/age-unknown baseline version two and duplicate receipt version one. | Clock movement is controlled in-process; no claim that the test changes the host clock or simulates process death. |
| Lifecycle and delivery failures | [Owner tests](../src/test/java/io/zooglass/runtime/EmbeddedRuntimeOwnerTest.java), [subscription failure tests](../src/test/java/io/zooglass/runtime/EmbeddedSubscriptionFailureTest.java) and [opening tests](../src/test/java/io/zooglass/runtime/EmbeddedSubscriptionOpeningTest.java) | Real SQLite write failures, startup cleanup, admission/close races, atomic baseline registration, terminal wakeup and slot release. |
| Framework/dependency boundary | [Archive checks](artifact.py) and [prepared verification](verify.py) | Explicit class allowlist, service/classifier byte parity, dependency inventory, `jdeps`, executable consumers and negative checks. |

The service comparison checks every example publication receipt and public state
at each step, then retries the partial-target input. It compares independently
constructed expected receipts as well as service/embedded equality. Freshness is
qualified separately so uncontrolled receipt timestamps do not disguise differences
or make otherwise equal outcomes incomparable.

## Progress API extension

The accepted [progress design](../../docs/design/embedded-progress-controls.md)
adds tracked sources and `advanceProgress`. The API was delivered in PR #285. Its final consumer/parity qualification was delivered in PR #286.
[Public API tests](../src/test/java/io/zooglass/embedded/EmbeddedProgressTests.java)
cover strict parsing, nullable immutable receipts, gap confirmation, late policies,
latest-boundary retries and SQLite reopen. [Composition tests](../src/test/java/io/zooglass/embedded/EmbeddedProgressCompositionTests.java)
cover mapped independent sources, required contributions, stream/range bounds and
status-only subscription delivery/overflow. [Lifecycle tests](../src/test/java/io/zooglass/runtime/EmbeddedProgressLifecycleTest.java)
cover expiry before controls, SQLite failure wakeup/recovery and shutdown ordering.

These are core API contracts using the real runtime. The initial walkthrough and
service-parity evidence above remain for untracked publications. The [progress walkthrough](../../examples/embedded-progress/README.md) now runs
against the isolated plain artifact in separate create/reopen JVMs. It verifies
recovered state before retrying, retained watermark versions and no retry delivery;
missing state and repeated creation are rejected. This proves orderly separate-process
recovery, not abrupt process-death behaviour.

[Progress service parity](../src/test/java/io/zooglass/runtime/EmbeddedProgressServiceParityTest.java)
uses the same fixed input fixtures with independent expected receipts and status,
then compares full public snapshots over actual HTTP and both WebSocket endpoints
in memory and SQLite modes. It covers a confirmed gap and late violation, a completed
prefix on another entity, and independently advancing sources. Freshness is disabled
in this fixture; the separate lifecycle tests cover expiry ordering. Shared progress strategy tests and
existing timeline-host regression checks continue to apply.

## Fact API extension

The [accepted fact design](../../docs/design/embedded-fact-controls.md) admits retained
collections/sums through publish and adds retireFacts. The core API was delivered in PR #288; recovery/interactions
qualification was delivered in PR #289. [Publication tests](../src/test/java/io/zooglass/embedded/EmbeddedFactPublicationTests.java)
and [retirement tests](../src/test/java/io/zooglass/embedded/EmbeddedFactRetirementTests.java)
cover memory/SQLite revisions, retractions/restoration,
first-fact target contrast, exact totals, canonical immutable retirement receipts,
capacity reclamation and basic reopen. [Failure tests](../src/test/java/io/zooglass/runtime/EmbeddedFactFailureTest.java)
verify real SQLite retirement failure, blocked-reader wakeup, failed/closed admission
and recovery without partial retirement.

[Interaction tests](../src/test/java/io/zooglass/embedded/EmbeddedFactInteractionTests.java)
cover unknown-fact retry without consumed identity/progress, atomic numeric-overflow
rollback, mapped canonical entities and required contributions, and retirement before
source observation. [Progress/delivery tests](../src/test/java/io/zooglass/embedded/EmbeddedFactProgressDeliveryTests.java)
cover late corrections, status-only updates, unchanged controls and bounded overflow.

[Recovery tests](../src/test/java/io/zooglass/runtime/EmbeddedFactRecoveryTest.java)
reject corrupt records/projections and incompatible configuration, verify failed
startup releases ownership and alarms, and exercise expiry-before-control and close
ordering with controlled clocks/latches. These clocks do not change the host clock.

[Crash tests](../src/test/java/io/zooglass/runtime/EmbeddedFactCrashTest.java) launch a
[test-only child](../src/test/java/io/zooglass/runtime/EmbeddedFactCrashChild.java)
that uses the public embedded API and real SQLite. The existing test JDBC wrapper
pauses before or after commit; the parent force-kills and joins the child before
opening the store. Four cases cover retraction and multi-field retirement at both
boundaries. They inspect recovered projections, counts and floors before retry,
then verify committed/duplicate or committed/unchanged results and no resurrection
from a retained create retry. The wrapper is absent from production artifacts.
This is process-death evidence on local SQLite, not power-loss/filesystem durability
or an exhaustive crash-point campaign.

The [fact consumer](../../examples/embedded-facts/README.md) has its own POM,
resolved independently against the audited plain library. Its final qualification
was delivered in PR #290. The initial orders and progress examples retain
their existing scope.

| Behaviour | Evidence | Boundary |
| --- | --- | --- |
| Corrections and withdrawals | The ordinary fact application checks two creates, a correction, withdrawal and restoration, with literal decimal totals and complete receipts. | Latest-revision and first-fact views deliberately return different target outcomes. |
| Retirement and capacity | The application retires an old birth across collection and sum fields, retries a retained create without resurrection and demonstrates tombstones retaining capacity until retirement. | Floors are per view; retirement is not source progress or an unlimited audit history. |
| Orderly recovery | `test_fact_application_across_processes` in [verify.py](verify.py) runs separate create/reopen JVMs, inspecting recovered state before retries. | Missing state and repeated creation are refused. Abrupt process death is qualified separately above. |
| Service equivalence | [EmbeddedFactServiceParityTest](../src/test/java/io/zooglass/runtime/EmbeddedFactServiceParityTest.java) uses actual `/events`, `/facts/retire` and HTTP reads in memory and SQLite. | Each implementation is checked against independent expectations before full snapshot comparison; no throughput claim. |
| Consumer integrity | Source, fixtures and prepared class fingerprints, isolated POM resolution and negative stale-artifact checks. | Tests execute prepared code and never compile or download. |

## Repeat the checks

Prepare explicitly, then run tests against those outputs. From `zooglass/`:

```sh
./mvnw --batch-mode package -DskipTests
python3 embedded/prepare.py
python3 embedded/verify.py
./mvnw --batch-mode surefire:test '-Dtest=Embedded*Tests,Embedded*Test'
```

The preparation commands may compile or download dependencies; verification never
invokes a build. See the [usage guide](README.md#prepare-and-verify) for offline cache
reuse. CI runs the Java contracts and isolated consumer verification. The existing
[deterministic timeline tests](../../workbench/docs/timeline-guide.md) continue to
exercise the same production runtime; the embedded API does not replace that host.

## Limits of the conclusion

This is a finite qualification of the documented profile, not proof of every
strategy combination or all application failure modes. Existing shared-runtime
strategy tests remain part of the evidence. It provides no embedded throughput,
total-heap, multi-owner, protected-access, PostgreSQL/HA or distributed-transaction
guarantee. Progress and fact extension evidence is separated above.
Coalescing, dynamic registration, callbacks,
Spring convenience, other JVM versions and JPMS remain outside this initial API.
Public artifact release and a long-term compatibility policy are separate decisions.


## Unsigned release packaging

The [candidate guide](release.md) describes explicit preparation from two clean
checkouts of one commit. The binary remains an audited subset of the same service
and runtime classifier classes. Matching sources, public API Javadoc and a resolved
versioned POM accompany it; every payload and dependency has a recorded hash.
Preparation compares unsigned payloads from both builds before retaining them.

[Release packaging tests](test_release.py) inspect the actual prepared artifacts
and reject altered bytes, inconsistent versions, stale provenance and wrong archive
inventories. [Consumer checks](verify.py) can use the retained candidate inputs and
resolved libraries without relying on a different checkout's build outputs.
This adds packaging evidence only. Historical public-release compatibility, signing, publisher
readiness and public distribution remain later work; no public release is claimed.


## Frozen consumer and store qualification

The [compatibility procedure](compatibility.md) adds independent manifest pins,
API/dependency checks and unchanged-bytecode plus recompiled-source execution against
candidate-only libraries. The [fixed consumer](compatibility/CompatibilityProbe.java)
checks literal version-seven state before retries and continues through version
thirteen on copies of the original SQLite store. API changes and dependency-byte
changes fail for classification; they are not automatically declared compatible.

[Test controls](test_compatibility.py) reject altered/resealed evidence and show that
valid but unexpected store state fails the consumer's semantic assertions. Original
frozen bytes are verified again afterwards. Self-baseline and unpublished candidate
comparison are labelled separately; neither claims a previous public release has
been upgraded. Public release qualification and signing remain separate gates.


## Release publication tooling

The [publication procedure](publication.md) separates signed-bundle preparation,
manual Central operations and downloaded-artifact consumer checks. Local qualification
uses disposable signatures, simulated Central responses and a loopback HTTP/Maven
rehearsal with the real candidate. Fixture evidence cannot approve a live promotion.
This does not establish publisher access, historical release compatibility or public
availability. Real staging, published-byte checks and release acceptance remain pending.

## Dynamic registration extension

The [registration qualification](registration-qualification.md) records additional
consumer, concurrency, process-death, service-parity and compatibility evidence for
the development API delivered after 0.1.2. It does not publish a new release.

## Durable output extension

The unreleased [worker guide](durable-output.md) covers a separate, opt-in
SQLite profile. The [fulfilment report](../../examples/embedded-fulfilment/qualification.md)
records process exits, duplicate handling and a paired comparison with ordinary SQLite.
