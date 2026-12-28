package io.zooglass.runtime;

import static io.zooglass.runtime.SqliteOutputTests.*;
import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

public class SqliteOutputCrashTest {
    @TempDir Path directory;

    public static void main(String[] args) throws Exception {
        var driver = new CrashBoundaryDriver(CrashBoundaryDriver.Boundary.valueOf(args[1]));
        var dir = Path.of(args[0]);
        var profile = StateRowJson.JSON.readValue(Files.readString(dir.resolve("profile")), OutputProfile.class);
        try (var owner = profile.reopen(dir.resolve("orders"), configuration(false))) {
            driver.arm(false);
            owner.apply(event("order", 2, "closed"));
            throw new AssertionError("Unexpected receipt delivery");
        }
    }

    @Timeout(60)
    @ParameterizedTest
    @ValueSource(strings = {"BEFORE_COMMIT", "AFTER_COMMIT"})
    void deathBeforeReceiptLeavesStateAndOutputTogether(String boundary) throws Exception {
        Path file = directory.resolve("orders");
        OutputProfile profile;
        try (var owner = OutputProfile.create(file, configuration(false), "worker", 10, 50000, 10000)) {
            profile = owner.outputProfile;
            owner.apply(event("order", 1, "open"));
        }
        Files.writeString(directory.resolve("profile"), StateRowJson.JSON.writeValueAsString(profile));
        killAtCommit(boundary);
        boolean committed = boundary.equals("AFTER_COMMIT");
        // Let the owner encounter the crash WAL before any inspection connection.
        try (var owner = profile.reopen(file, configuration(false))) {
            var view = owner.projectedSnapshot("dispatch", "order-42").orElseThrow();
            assertThat(view.version()).isEqualTo(committed ? 2 : 1);
            assertThat(view.data().get("order").get("value").asText()).isEqualTo(committed ? "closed" : "open");
        }
        assertThat(records(file)).hasSize(committed ? 2 : 1);
        try (var owner = profile.reopen(file, configuration(false))) {
            var result = owner.apply(event("order", 2, "closed"));
            assertThat(result.status()).isEqualTo(committed ? "duplicate" : "committed");
            assertThat(result.version()).isEqualTo(2);
        }
        assertThat(records(file)).extracting(OutputRecord::offset).containsExactly(1L, 2L);
    }

    private void killAtCommit(String boundary) throws Exception {
        String classpath = System.getProperty("surefire.test.class.path", System.getProperty("java.class.path"));
        var args = directory.resolve("java.args");
        Files.writeString(args, "-cp\n\"" + classpath.replace("\\", "\\\\").replace("\"", "\\\"") + "\"\n");
        var log = directory.resolve("child.log");
        String binary = System.getProperty("os.name").startsWith("Windows") ? "java.exe" : "java";
        var child = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", binary).toString(),
                "-XX:TieredStopAtLevel=1", "@" + args, getClass().getName(), directory.toString(), boundary)
                .redirectErrorStream(true).redirectOutput(log.toFile()).start();
        try {
            long start = System.nanoTime();
            while (child.isAlive() && System.nanoTime() - start < TimeUnit.SECONDS.toNanos(30)) {
                if (Files.readString(log).contains("CRASH_BOUNDARY " + boundary)) break;
                Thread.sleep(25);
            }
            assertThat(Files.readString(log)).contains("CRASH_BOUNDARY " + boundary);
            assertThat(child.isAlive()).isTrue();
        } finally {
            child.destroyForcibly();
            assertThat(child.waitFor(10, TimeUnit.SECONDS)).isTrue();
        }
        assertThat(child.exitValue()).isNotZero();
    }
}
