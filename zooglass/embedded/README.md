# Embedded JVM packaging proof

This is the first slice of the [embedded runtime design](../../docs/design/embedded-jvm-runtime.md).
It checks whether a Java 25 application can run the shared reconciliation and
SQLite code without the ZooGlass service or Spring on its classpath. There is
**no supported embedding API yet**. The package-local [probe](consumer/PackagingProbe.java)
uses internal classes for this check only.

## Prepare and verify

Run from `zooglass/` with JDK 25 and Python 3.9 or later. If the current service
and runtime classifier have already been packaged, skip the first command.

```sh
./mvnw --batch-mode clean package -DskipTests
python3 embedded/prepare.py
python3 embedded/verify.py
```

[Preparation](prepare.py) reads `target/zooglass.jar` and
`target/zooglass-runtime.jar`. It writes the plain JAR and its independent
[consumer metadata](pom.xml) to `embedded/target/proof/`. Use the script to
assemble the JAR. The POM describes the artifact and has no sources to compile.

Preparation installs the artifact into a temporary Maven repository, resolves
the [example consumer](consumer/pom.xml) there and compiles only the probe.
Maven can download external dependencies. To reuse a populated cache offline,
run the following in place of the preparation command. The temporary copy
excludes `io/zooglass` and is removed after preparation.

```sh
MAVEN_ARGS=--offline python3 embedded/prepare.py --seed "$HOME/.m2/repository"
```

[Verification](verify.py) runs against prepared artifacts. It never invokes
Maven or a compiler. Repeat preparation after changing either input JAR, the
allowlist, the POMs or the probe. Rebuild the service first if its sources changed.

## What the proof checks

* [The allowlist](classes.txt) names top-level classes relative to
  `io.zooglass`. Each entry includes its nested classes. [Archive checks](artifact.py)
  compare their bytes with both production JARs. The only other entry allowed
  is the repository's [MIT notice](../../LICENSE).
* The consumer declares only `io.zooglass:zooglass-embedded`. Its resolved
  external JARs must match the service's Jackson annotations, core and databind,
  SLF4J API and SQLite JDBC byte for byte. An SLF4J warning about a missing
  provider is expected because the proof supplies no logging backend.
* `jdeps` checks class references with just those five external JARs available.
  The probe parses a configuration and publication, applies the publication in
  memory and checks the projected value and version. It then commits to a new
  SQLite database, closes and reopens it in the same JVM, and checks duplicate
  recognition and the recovered projection.
* Negative tests remove a referenced class, alter a production class, add Boot
  auto-configuration metadata and introduce an extra consumer dependency.

The shared coordinator still references internal classes for other modes,
including PostgreSQL and HA. Their presence conveys no support for those modes.
The proof includes no PostgreSQL driver, service launcher, web server or
simulation host. Review changes to the allowlist and dependency inventory
together with the packaging checks before widening this boundary.
