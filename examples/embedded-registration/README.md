# Add a view to an embedded application

This Java 25 application uses only the public embedded API. It registers a definition
after an input has already arrived, verifies there is no backfill, subscribes and
publishes new input. A second process reopens SQLite using the retained catalogue
and pending addition, then verifies the definition, data and duplicate receipt.

## Use the published library

Embedded 0.1.3 includes `registerView`. Use JDK 25 and run from this example's
directory:

```sh
../../zooglass/mvnw --batch-mode compile \
  org.apache.maven.plugins:maven-dependency-plugin:3.9.0:copy-dependencies \
  -Dzooglass.embedded.version=0.1.3 \
  -DincludeScope=runtime -DoutputDirectory=target/lib
```

The explicit version selects Maven Central instead of the [POM](pom.xml)'s local
snapshot default. This compiles the consumer application and resolves its runtime
dependencies. If you copy it into your own project, use your installed `mvn` or
Maven wrapper instead.

## Run creation and recovery separately

From `examples/embedded-registration/`, use a new directory:

```sh
work=$(mktemp -d)
java --enable-native-access=ALL-UNNAMED \
  -cp 'target/classes:target/lib/*' \
  example.EmbeddedRegistration "$work/registration" create
java --enable-native-access=ALL-UNNAMED \
  -cp 'target/classes:target/lib/*' \
  example.EmbeddedRegistration "$work/registration" reopen
```

`create` refuses an existing directory and `reopen` refuses a missing database.
On Windows use `;` between classpath entries and choose a writable temporary path
instead of the shell's `mktemp`. Keep the files until both commands finish, then
remove the temporary directory when you no longer need it.

The example deliberately exits after successful registration while leaving its
pending intent unpromoted. Reopening combines that intent with the old compatible
catalogue, then writes `recovered-catalogue.json` for inspection. It does not delete
or replace the original files. A production application must atomically promote
its authoritative catalogue before clearing intent, serialize configuration edits,
and hold affected ingress if it needs a precise cutover. File contents are forced;
this example does not qualify directory durability or power-loss recovery.

Registration adds definitions over existing sources. Identical normalized definitions
are unchanged; different definitions with the same ID conflict. Existing source
progress and retained publication identities continue to apply. See the
[integration guide](../../zooglass/embedded/integration-guide.md#register-a-view-after-startup)
for the complete restart and failure contract.

## Contributor preparation

To test a local development artifact, run from the repository's `zooglass/`
directory:

```sh
./mvnw --batch-mode -DskipTests package
python3 embedded/prepare.py --seed "$HOME/.m2/repository"
java --enable-native-access=ALL-UNNAMED \
  -cp 'embedded/target/proof/registration-classes:embedded/target/proof/lib/*' \
  example.EmbeddedRegistration /tmp/zooglass-registration-example create
java --enable-native-access=ALL-UNNAMED \
  -cp 'embedded/target/proof/registration-classes:embedded/target/proof/lib/*' \
  example.EmbeddedRegistration /tmp/zooglass-registration-example reopen
python3 embedded/verify.py
```

Choose a new directory for `create`. Preparation compiles the application against
the isolated development artifact and retains its verified dependencies.
Verification uses those prepared artifacts and does not invoke a build.
