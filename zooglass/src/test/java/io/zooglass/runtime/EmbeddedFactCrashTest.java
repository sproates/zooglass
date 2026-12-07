package io.zooglass.runtime;

import static org.assertj.core.api.Assertions.assertThat;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import tools.jackson.databind.json.JsonMapper;

@Timeout(60)
class EmbeddedFactCrashTest {
    private static final JsonMapper JSON = new JsonMapper();
    @TempDir Path directory;

    @ParameterizedTest
    @CsvSource({"BEFORE_COMMIT,retract", "AFTER_COMMIT,retract", "BEFORE_COMMIT,retire", "AFTER_COMMIT,retire"})
    void processDeathLeavesAnAtomicOutcomeAndRetryUsesThePublicFacade(String boundary, String operation) throws Exception {
        String config = JSON.writeValueAsString(FactFixtures.scores("sqlite"));
        var options = EmbeddedOptions.sqlite(directory.resolve("state.sqlite"), 1);
        String first = JSON.writeValueAsString(FactFixtures.event(1, 1, 1, "create", "{\"points\":2}"));
        try (var runtime = EmbeddedRuntime.open(config, options)) {
            assertThat(runtime.publish(first).version()).isEqualTo(1L);
            assertThat(runtime.publish(JSON.writeValueAsString(
                    FactFixtures.event(2, 2, 1, "create", "{\"points\":3}"))).version()).isEqualTo(2L);
        }
        String command = operation.equals("retire") ? """
                {"viewId":"corrected","entityId":"game","fields":["score","goals"],"minimumBirthSequence":2}
                """ : JSON.writeValueAsString(FactFixtures.event(3, 1, 2, "retract", "{}"));
        Files.writeString(directory.resolve("configuration.json"), config);
        Files.writeString(directory.resolve("operation.json"), command);
        Path log = directory.resolve("child.log");
        Process child = start(boundary, operation, log);
        try {
            await(child, log, "CRASH_READY");
            child.getOutputStream().write("RUN\n".getBytes(StandardCharsets.UTF_8));
            child.getOutputStream().flush();
            await(child, log, "CRASH_BOUNDARY " + boundary);
            child.destroyForcibly();
            assertThat(child.waitFor(10, TimeUnit.SECONDS)).isTrue();
            assertThat(child.exitValue()).isNotZero();
            assertThat(Files.readString(log)).doesNotContain("CRASH_RETURNED");
        } finally {
            if (child.isAlive()) child.destroyForcibly();
            assertThat(child.waitFor(10, TimeUnit.SECONDS)).isTrue();
            child.getOutputStream().close();
        }
        boolean committed = boundary.equals("AFTER_COMMIT");
        try (var recovered = EmbeddedRuntime.open(config, options)) {
            // Observe recovered projections and every affected floor before retry can change them.
            var before = JSON.readTree(recovered.snapshot("corrected", "game").orElseThrow().json());
            assertThat(before.path("version").longValue()).isEqualTo(committed ? 3 : 2);
            assertThat(before.at("/data/score").intValue()).isEqualTo(committed ? 3 : 5);
            assertThat(before.at("/data/goals")).hasSize(committed ? 1 : 2);
            for (String field : new String[]{"goals", "score"}) {
                var facts = before.at("/status/fields/" + field + "/facts");
                assertThat(facts.path("minimumBirthSequence").longValue())
                        .isEqualTo(operation.equals("retire") && committed ? 2 : 1);
                assertThat(facts.path("retainedCount").intValue())
                        .isEqualTo(operation.equals("retire") && committed ? 1 : 2);
                assertThat(facts.path("activeCount").intValue()).isEqualTo(committed ? 1 : 2);
            }
            assertThat(JSON.readTree(recovered.snapshot("original", "game").orElseThrow().json())
                    .at("/data/score").intValue()).isEqualTo(5);
            if (operation.equals("retire")) {
                var retry = recovered.retireFacts(command);
                assertThat(retry.status()).isEqualTo(committed ? "unchanged" : "committed");
                assertThat(retry.version()).isEqualTo(3L);
                assertThat(retry.floors()).containsEntry("goals", 2L).containsEntry("score", 2L);
            } else {
                var retry = recovered.publish(command);
                assertThat(retry.status()).isEqualTo(committed ? "duplicate" : "committed");
                assertThat(retry.version()).isEqualTo(3L);
                assertThat(retry.targets().getFirst().reason()).isEqualTo("factImmutable");
                assertThat(retry.targets().getLast().status()).isEqualTo("accepted");
            }
            var after = recovered.snapshot("corrected", "game").orElseThrow();
            assertThat(JSON.readTree(after.json()).at("/data/score").intValue()).isEqualTo(3);
            assertThat(recovered.publish(first).status()).isEqualTo("duplicate");
            assertThat(recovered.snapshot("corrected", "game").orElseThrow()).isEqualTo(after);
        }
    }

    private Process start(String boundary, String operation, Path log) throws Exception {
        String classpath = System.getProperty("surefire.test.class.path", System.getProperty("java.class.path"));
        Path arguments = directory.resolve("java.args");
        Files.writeString(arguments, "-cp\n" + quoted(classpath) + "\n" + EmbeddedFactCrashChild.class.getName()
                + "\n" + quoted(directory.toString()) + "\n" + boundary + "\n" + operation + "\n");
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

    private static String quoted(String value) {
        return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }
}
