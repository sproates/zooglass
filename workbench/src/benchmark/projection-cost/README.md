# Matched projection cost comparison

This harness implements the [finite protocol](../../../../docs/design/projection-cost-comparison.md).
It compares two pinned production runtimes using the same thin harness, dependencies,
JVM and workload. It does not run during ordinary tests and claims no service or
multicore throughput result.

Use a **clean, committed harness checkout**, with Workbench dependencies installed.
Preserve unrelated experiment artifacts in their original checkout. Prepare clean
detached runtime checkouts at `a9a1a9c` and `f3f106a` (the latter has the reviewed
`ee7cc87` tree). The preparation output must be a new directory outside all three
checkouts. From the harness checkout's `workbench/` directory:

```sh
npm run prepare:projection-cost -- /absolute/original-checkout /absolute/projected-checkout /absolute/new-preparation-directory
```

This is an explicit build command. It serially cleans/builds/installs both runtime
classifiers, builds the common thin harness, captures shared dependency hashes,
and runs each arm's untimed `--verify`. Do not run Maven concurrently against the
shared local repository during preparation. Third-party dependencies reuse the
local Maven cache; the installed runtime hash is checked against the freshly built
candidate before and after harness compilation. Each prepared JAR is read-only.
The output's `ready.json` binds the successful correctness evidence to the exact
artifact manifest. Failed preparation cannot produce readiness.

Focused tooling tests require no Java builds or measured workload:

```sh
node --import tsx --test test/benchmark-projection-cost.test.ts test/benchmark-projection-cost-signals.test.ts test/benchmark-projection-artifacts.test.ts
```

After protocol/harness review and explicit agreement to the single measured invocation:

```sh
npm run benchmark:projection-cost -- /absolute/preparation/ready.json /absolute/new-evidence-directory 'AC power; other applications active; no CPU isolation'
```

The command refuses a changed harness checkout, modified artifacts/JVM, injected
JVM options, missing readiness evidence or an existing evidence directory. It runs
18 processes once, stops on invalid evidence, reaps its child on interruption and
retains partial evidence. No resume, replacement attempts, pilot or adaptive counts
are provided. Read `assessment.json` and every paired observation, including regressions.
Seals detect evidence changes; they are not signatures or independent attestation.
