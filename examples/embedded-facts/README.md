# Embedded facts, corrections and retirement

This Java 25 application keeps a corrected score and its contributing goals inside
an ordinary JVM process. The same inputs also feed a `firstFact` view so you can
see which targets accept a correction and which preserve the original fact.

ZooGlass owns the retained fact state and exact decimal total. The application owns
when to publish corrections, when it is safe to retire old births, and when to
close its local runtime. Neither view is an unlimited audit history or business
approval.

## Use the published library

Use JDK 25. From this example's directory in a ZooGlass checkout, run:

```sh
../../zooglass/mvnw --batch-mode compile \
  org.apache.maven.plugins:maven-dependency-plugin:3.9.0:copy-dependencies \
  -DincludeScope=runtime -DoutputDirectory=target/lib
```

The [POM](pom.xml) defaults to released `io.zooglass:zooglass-embedded:0.1.0`
from Maven Central. This compiles only this consumer application; it does not
build ZooGlass. If you copy the example into your own project, use your installed
`mvn` or Maven wrapper instead. Follow the [integration recipe](../../zooglass/embedded/integration-guide.md)
when adapting its configuration and receipt handling.

## Run memory, then separate SQLite processes

From `examples/embedded-facts/`, run the memory case first. The `-` database argument
is unused in memory mode; no database file is created.

```sh
java --enable-native-access=ALL-UNNAMED \
  -cp 'target/classes:target/lib/*' \
  example.EmbeddedFacts configuration.json publications.json controls.json - memory
```

For persistence, create a new directory and run two separate Java processes:

```sh
work=$(mktemp -d)
java --enable-native-access=ALL-UNNAMED \
  -cp 'target/classes:target/lib/*' \
  example.EmbeddedFacts configuration.json publications.json controls.json "$work/facts.sqlite" create

java --enable-native-access=ALL-UNNAMED \
  -cp 'target/classes:target/lib/*' \
  example.EmbeddedFacts configuration.json publications.json controls.json "$work/facts.sqlite" reopen
```

Use `;` between classpath entries on Windows and supply a temporary path instead of
`mktemp`. Each successful command ends with `Embedded facts memory passed`,
`Embedded facts create passed` or `Embedded facts reopen passed`.

The SQLite run uses `facts.sqlite` for corrections and `facts.sqlite.capacity` for
the independent capacity example. Creation reserves both paths and refuses existing files; if the capacity path
already exists, it removes only the main file just created by this invocation. Reopening
requires both to exist. Keep both files until recovery finishes, then remove the
temporary directory when you no longer need them. Recovery checks state before
retrying any publication or retirement control. If a walkthrough fails after it has
started processing, keep its files for diagnosis and use a fresh directory for a
new run.

## What the example checks

The five [publications](publications.json) describe two creates followed by a
correction, withdrawal and restoration of the first birth:

1. Both views receive values 0.1 and 0.2, giving an exact total of 0.3.
2. A correction changes the first value to 0.125. `corrected` becomes 0.325;
   `original` rejects that target with `factImmutable` and remains 0.3.
3. Withdrawal leaves one active fact and total 0.2. Its tombstone remains retained.
4. A higher revision restores the first fact with value 0.3, giving total 0.5.
5. [Retirement](controls.json) moves both corrected fields' floors to 2 in one
   operation. Birth 1 disappears from the collection and total together; birth 2
   remains, with total 0.2. The original view retains its own facts and total 0.3.

The application checks full publication and retirement receipts, canonical field
order, exact totals, active/retained counts and floors. A retained retry of the
original create returns its version-one receipt without resurrecting retired data.
Repeating retirement is `unchanged` at the current runtime version, and a lower
floor is `backwardsFactFloor`. Recovery also checks subscription baselines and that
these retries cause no new delivery.

The separate [one-fact configuration](capacity-configuration.json) demonstrates
capacity reclamation. After creating and withdrawing a fact, another create fails
with `factLimit`: the tombstone still occupies capacity. Retiring only the corrected
view is insufficient because the original view keeps its fact. Once both views
retire the old birth, the exact rejected publication can be retried successfully.
Its input files are [capacity publications](capacity-publications.json) and
[capacity controls](capacity-controls.json).

## Evidence and limits

The example uses the public embedded API and its own JSON parser, with no service
process or internal runtime imports. Memory and SQLite use the same fixed inputs
and expectations. Separate-process reopen proves orderly persistence recovery;
crash boundaries are qualified separately in the [qualification report](../../zooglass/embedded/qualification.md).

The source in each example is untracked: facts do not require watermarks.
Source publication identities, fact birth/revision identities and retirement floors
serve different purposes. An app still owns its upstream checkpoint and cannot
assume its own transaction shares ZooGlass's commit. SQLite is exclusively owned
on a suitable local filesystem. See the [fact contract](../../zooglass/docs/fact-collections.md)
for rejection, numeric and retention limits.

## Contributor qualification

To test unpublished ZooGlass changes, use the separate
[prepare and verify workflow](../../zooglass/embedded/README.md#prepare-and-verify).
It explicitly overrides the example's release version with the prepared candidate
and runs the compiled examples from its proof directory. Do not use the Central
commands above as evidence that an unpublished candidate works.
