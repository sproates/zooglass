# Add a view to an embedded application

This Java 25 application uses only the public embedded API. It registers a definition
after an input has already arrived, verifies there is no backfill, subscribes and
publishes new input. A second process reopens SQLite using the retained catalogue
and pending addition, then verifies the definition, data and duplicate receipt.

**Development build only:** published 0.1.2 does not contain `registerView`.
The application has its own Maven POM; the explicit packaging preparation compiles
it against the isolated development artifact and retains its verified dependencies.
From the repository's `zooglass/` directory:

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

Choose a new directory: `create` refuses an existing directory and `reopen` refuses
a missing database. Windows uses `;` rather than `:` between classpath entries.
Verification uses prepared artifacts and does not invoke a build.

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
