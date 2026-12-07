package io.zooglass.runtime;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

/** Test-only child: the public facade calls real SQLite through boundary instrumentation. */
public final class EmbeddedFactCrashChild {
    public static void main(String[] args) throws Exception {
        Path directory = Path.of(args[0]);
        var driver = new CrashBoundaryDriver(CrashBoundaryDriver.Boundary.valueOf(args[1]));
        try (var runtime = EmbeddedRuntime.open(Files.readString(directory.resolve("configuration.json")),
                    EmbeddedOptions.sqlite(directory.resolve("state.sqlite"), 1));
                var commands = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
            System.out.println("CRASH_READY");
            System.out.flush();
            if (!"RUN".equals(commands.readLine())) throw new IllegalArgumentException("Expected RUN");
            driver.arm(false);
            String input = Files.readString(directory.resolve("operation.json"));
            if (args[2].equals("retire")) runtime.retireFacts(input);
            else if (args[2].equals("retract")) runtime.publish(input);
            else throw new IllegalArgumentException("Unknown operation");
            System.out.println("CRASH_RETURNED");
        }
    }
}
