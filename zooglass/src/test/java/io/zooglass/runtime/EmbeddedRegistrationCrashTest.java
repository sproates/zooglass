package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.RuntimeUnavailableException;
import io.zooglass.embedded.ViewRegistrationResult;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.DriverManager;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ArrayNode;

@Timeout(60)
class EmbeddedRegistrationCrashTest {
    private static final JsonMapper JSON = new JsonMapper();
    private static final String INITIAL = """
            {"contractVersion":2,"storage":"sqlite","maxStreams":10,"identityWindow":10,
             "maxHistoryEntries":10,"sources":[{"id":"feed","epoch":"v1"}],
             "views":[{"id":"base","fields":{
              "value":{"sourceId":"feed","type":"reading","mode":"latestBySequence"}}}]}
            """;
    private static final String ADDED = """
            {"id":"added","fields":{"value":{"sourceId":"feed","type":"reading",
             "mode":"latestBySequence","freshness":{"mode":"receiptAge","staleAfterMillis":86400000}}}}
            """;
    @TempDir Path directory;

    @ParameterizedTest
    @ValueSource(strings = {"INTENT_ONLY", "BEFORE_COMMIT", "AFTER_COMMIT", "RETURNED"})
    void processDeathPreservesAtomicRegistrationAndPendingIntentCompletesDesiredRecovery(String boundary) throws Exception {
        var database = directory.resolve("state.sqlite");
        var options = EmbeddedOptions.sqlite(database, 1);
        String first = event(1, 11);
        try (var runtime = EmbeddedRuntime.open(INITIAL, options)) {
            assertThat(runtime.publish(first).version()).isEqualTo(1L);
        }
        Files.writeString(directory.resolve("catalogue.json"), INITIAL);
        Files.writeString(directory.resolve("definition.json"), ADDED);
        var log = directory.resolve("child.log");
        Process child = start(boundary, log);
        try {
            await(child, log, "CRASH_READY");
            child.getOutputStream().write("RUN\n".getBytes(StandardCharsets.UTF_8));
            child.getOutputStream().flush();
            await(child, log, "CRASH_BOUNDARY " + boundary);
            child.destroyForcibly();
            assertThat(child.waitFor(10, TimeUnit.SECONDS)).isTrue();
            assertThat(child.exitValue()).isNotZero();
            assertThat(Files.readString(log).contains("REGISTRATION_RESULT REGISTERED"))
                    .isEqualTo(boundary.equals("RETURNED"));
        } finally {
            if (child.isAlive()) child.destroyForcibly();
            assertThat(child.waitFor(10, TimeUnit.SECONDS)).isTrue();
            child.getOutputStream().close();
        }
        boolean committed = boundary.equals("AFTER_COMMIT") || boundary.equals("RETURNED");
        // Inspect before expanded startup: startup itself can complete the pending addition.
        inspectStoredConfiguration(database, committed);
        assertThat(Files.readString(directory.resolve("catalogue.json"))).isEqualTo(INITIAL);
        assertThat(Files.readString(directory.resolve("pending.json"))).isEqualTo(ADDED);
        if (committed) {
            assertThatThrownBy(() -> EmbeddedRuntime.open(INITIAL, options)).isInstanceOf(RuntimeUnavailableException.class);
        } else {
            try (var original = EmbeddedRuntime.open(INITIAL, options)) {
                assertThat(original.snapshot("added", "item")).isEmpty();
                assertThat(original.publish(first).status()).isEqualTo("duplicate");
            }
        }
        var expanded = JSON.readTree(Files.readString(directory.resolve("catalogue.json")));
        ((ArrayNode) expanded.path("views")).add(JSON.readTree(Files.readString(directory.resolve("pending.json"))));
        String desired = JSON.writeValueAsString(expanded);
        try (var recovered = EmbeddedRuntime.open(desired, options)) {
            assertThat(recovered.snapshot("base", "item").orElseThrow().version()).isEqualTo(1);
            assertThat(JSON.readTree(recovered.snapshot("base", "item").orElseThrow().json())
                    .at("/data/value/number").intValue()).isEqualTo(11);
            assertThat(recovered.snapshot("added", "item").orElseThrow().version()).isZero();
            assertThat(recovered.registerView(ADDED)).isEqualTo(ViewRegistrationResult.UNCHANGED);
            var duplicate = recovered.publish(first);
            assertThat(duplicate.status()).isEqualTo("duplicate");
            assertThat(duplicate.version()).isEqualTo(1L);
            assertThat(duplicate.targets()).extracting(target -> target.viewId()).containsExactly("base");
            assertThat(recovered.snapshot("added", "item").orElseThrow().version()).isZero();
            assertThat(recovered.publish(event(2, 22)).version()).isEqualTo(2L);
            assertThat(JSON.readTree(recovered.snapshot("added", "item").orElseThrow().json())
                    .at("/data/value/number").intValue()).isEqualTo(22);
        }
        // Complete the host workflow only after recovery; a subsequent ordinary reopen needs no intent.
        Files.writeString(directory.resolve("catalogue.json"), desired);
        Files.delete(directory.resolve("pending.json"));
        try (var reopened = EmbeddedRuntime.open(Files.readString(directory.resolve("catalogue.json")), options)) {
            assertThat(reopened.registerView(ADDED)).isEqualTo(ViewRegistrationResult.UNCHANGED);
            assertThat(reopened.publish(event(2, 22)).status()).isEqualTo("duplicate");
        }
    }

    private static void inspectStoredConfiguration(Path database, boolean committed) throws Exception {
        try (var connection = DriverManager.getConnection("jdbc:sqlite:file:" + database.toUri().getRawPath() + "?mode=ro");
                var statement = connection.createStatement()) {
            try (var row = statement.executeQuery("SELECT configuration, version FROM runtime WHERE id=1")) {
                assertThat(row.next()).isTrue();
                var views = JSON.readTree(row.getString(1)).path("views");
                assertThat(views.size()).isEqualTo(committed ? 2 : 1);
                assertThat(views.get(0).path("id").stringValue()).isEqualTo("base");
                if (committed) assertThat(views.get(1).path("id").stringValue()).isEqualTo("added");
                assertThat(row.getLong(2)).isEqualTo(1);
            }
            try (var row = statement.executeQuery("PRAGMA user_version")) {
                assertThat(row.next()).isTrue();
                assertThat(row.getInt(1)).isEqualTo(committed ? 5 : 4);
            }
        }
    }

    private Process start(String boundary, Path log) throws Exception {
        String classpath = System.getProperty("surefire.test.class.path", System.getProperty("java.class.path"));
        var arguments = directory.resolve("java.args");
        Files.writeString(arguments, "-cp\n" + quoted(classpath) + "\n" + EmbeddedRegistrationCrashChild.class.getName()
                + "\n" + quoted(directory.toString()) + "\n" + boundary + "\n");
        String binary = System.getProperty("os.name").startsWith("Windows") ? "java.exe" : "java";
        return new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", binary).toString(),
                "-XX:TieredStopAtLevel=1", "@" + arguments).redirectErrorStream(true).redirectOutput(log.toFile()).start();
    }

    private static void await(Process child, Path log, String marker) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(15);
        while (System.nanoTime() < deadline) {
            String output = Files.readString(log);
            if (output.lines().anyMatch(marker::equals)) return;
            if (!child.isAlive()) throw new AssertionError("Child exited before " + marker + "\n" + output);
            Thread.sleep(10);
        }
        throw new AssertionError("Child did not reach " + marker + "\n" + Files.readString(log));
    }

    private static String event(long sequence, int number) {
        return """
                {"sourceId":"feed","epoch":"v1","sourceEntityId":"item","publicationSequence":%d,
                 "type":"reading","payload":{"number":%d}}
                """.formatted(sequence, number);
    }

    private static String quoted(String value) {
        return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }
}
