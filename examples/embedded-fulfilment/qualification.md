# What survives a worker crash?

The worker starts with five pending revisions. The test process stops a
child JVM at revision 4, then opens both databases in a fresh JVM. This
is the first revision that creates work in the destination.

| Worker stopped | Inbox through | Stored review | ZooGlass head | On retry |
| --- | ---: | --- | ---: | --- |
| Just before destination commit | 3 | None | 4 | Apply 4 and acknowledge it |
| After destination commit, before acknowledgement | 4 | Review | 4 | Check identical envelope and acknowledge it |

In both cases the final inbox contains offsets 1 to 5, with one review
at 4 and one withdrawal at 5. The order ends on hold. A second drain does
nothing. The alternative history ends on hold without either action.

[Recovery tests](verify.py) also abort or silently suppress the review insert after the inbox
and order writes. Neither survives. They check a missing, stale or unrelated
destination, a wrong feed, a gap and conflicting duplicate content.
The [owner tests](../../zooglass/src/test/java/io/zooglass/runtime/SqliteOutputCrashTest.java)
cover the other boundary, including process death around acknowledgement.
These results cover a local process exit with the files intact. They cannot
establish recovery from disk loss, independent restores or a remote side effect.

## What retaining revisions costs

[OutputCost](src/test/java/example/OutputCost.java) runs one warm-up pair
and five measured pairs, alternating which mode runs first. Each uses fresh
SQLite files and the same precomputed 500 inputs for one entity. After
order and payment, 498 inventory updates alternate between held and reserved.
The worker stays offline. Each run checks input decisions and version 500,
compares the complete reopened public snapshot across modes and checks the
retained count, cursor and bytes where applicable.

From this directory after [preparation](README.md#try-it):

```sh
java --enable-native-access=ALL-UNNAMED \
  -cp 'target/classes:target/test-classes:../../zooglass/embedded/target/proof/lib/*' \
  example.OutputCost configuration.json "$(mktemp -d)/sample"
```

On 29 December 2026, Apple M5 Pro, macOS arm64, OpenJDK 25.0.5.0.2,
SQLite JDBC 3.54.1.0, development library SHA-256
`55b3d1ee8545993854e64f8edd31a761764bda52de068c5864b57e8f77e0ec5f`.
Discard pair 0. The table gives medians across the remaining pairs.

| Measurement | Ordinary SQLite | With 500 pending |
| --- | ---: | ---: |
| Mean time per publication including receipt check | 136 µs | 158 µs |
| Main file after clean close | 36 KiB | 1,044 KiB |
| Logical pending bytes | 0 | 865,885 |
| Reopen including validation | 3.81 ms | 12.18 ms |

The clearest cost was keeping full snapshots. Reopening also validates
the pending records. The write means varied from 125 to 153 µs without
recording and 139 to 194 µs with it. These are short runs in one JVM
with warm filesystem caches. File size excludes transient journals and
the destination. This measures neither drain time nor sustained capacity.

## Scope decision

Keep this interface embedded for now. One trusted application can own
both the local cursor and the destination retry policy. A standalone
reader would need an explicit grant to see every entity, authority to
prune records, and rules for competing workers and failover. A remote
consumer should have a concrete use case and tests for those decisions
before exposing a network endpoint.
