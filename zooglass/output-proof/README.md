# Output preparation component proof

This separate executable uses the production runtime dependency and broadcaster
with a controlled, bounded sink. It contains no replacement reconciliation or
output serializer and does not ship inside the service JAR.

Prepare artifacts explicitly from `workbench/`:

```sh
npm run prepare:output-proof
```

Preparation installs the freshly built runtime classifier and packages this host.
The runner checks that the host embeds the exact supplied runtime JAR before each
process. Neither tests nor execution invokes Maven.

After review and authorisation, run the fixed campaign from a clean, committed
checkout with a **new** output directory outside the public repository:

```sh
npm run benchmark:output-proof -- \
  ../../artifacts/output-proof-YYYYMMDD \
  ../zooglass/output-proof/target/zooglass-output-proof.jar \
  ../zooglass/target/zooglass-runtime.jar \
  'Record power, host contention and placement conditions here.'
```

This campaign runner requires a POSIX host for its signal-and-reap lifecycle;
Windows execution is rejected before starting a child. SIGINT/SIGTERM cancel the
active child, await its close, retain cleanup evidence, then return interruption.

The [accepted duration amendment](../../docs/design/output-component-duration-amendment.md)
uses 27 fresh processes, three arms and shapes, four warm-up and 128 measured
batches. Its [completed invocation](../../workbench/evidence/output-component-v2-20261128.md)
found no qualifying candidate. Do not repeat the invocation without a new decision.
A failed validity/resource/correctness check stops the invocation. Existing output
is not resumed, overwritten or replaced. Component improvement does not establish
service throughput or authorise a production release.

The CPU interval includes the common boundary-counter reads, submission and full
output drain. CPU deltas are taken inside that enclosing wall interval; allocation
and counters add the same declared observer work to all arms. `coordinatorCallNanos`
measures the enclosing apply calls, not a claim of separately measured lock-hold
CPU time. The independent oracle checks semantic JSON after timing, so object-key
iteration order cannot turn equivalent output into divergence.

The [28 November invocation](../../workbench/evidence/output-component-20261128.md)
stopped for insufficient accumulated timing in the first inline process. It must
not be resumed or repeated under this frozen protocol.
