package io.zooglass.runtime;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.ViewRegistrationResult;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.concurrent.CountDownLatch;

/** Public-facade child using real SQLite and the existing commit-boundary instrumentation. */
public final class EmbeddedRegistrationCrashChild {
    public static void main(String[] args) throws Exception {
        Path directory = Path.of(args[0]);
        String boundary = args[1];
        var driver = new CrashBoundaryDriver(switch (boundary) {
            case "BEFORE_COMMIT" -> CrashBoundaryDriver.Boundary.BEFORE_COMMIT;
            case "AFTER_COMMIT" -> CrashBoundaryDriver.Boundary.AFTER_COMMIT;
            default -> CrashBoundaryDriver.Boundary.AFTER_ACK;
        });
        try (var runtime = EmbeddedRuntime.open(Files.readString(directory.resolve("catalogue.json")),
                    EmbeddedOptions.sqlite(directory.resolve("state.sqlite"), 1));
                var commands = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
            System.out.println("CRASH_READY");
            System.out.flush();
            if (!"RUN".equals(commands.readLine())) throw new IllegalArgumentException("Expected RUN");
            String definition = Files.readString(directory.resolve("definition.json"));
            try (var intent = FileChannel.open(directory.resolve("pending.json"),
                    StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE)) {
                var bytes = ByteBuffer.wrap(definition.getBytes(StandardCharsets.UTF_8));
                while (bytes.hasRemaining()) intent.write(bytes);
                intent.force(true);
            }
            if (boundary.equals("INTENT_ONLY")) pause(boundary);
            driver.arm(false);
            var result = runtime.registerView(definition);
            if (result != ViewRegistrationResult.REGISTERED) throw new AssertionError("Expected first registration");
            System.out.println("REGISTRATION_RESULT " + result);
            System.out.flush();
            if (boundary.equals("RETURNED")) pause(boundary);
            throw new AssertionError("Registration escaped requested crash boundary");
        }
    }

    private static void pause(String boundary) throws InterruptedException {
        System.out.println("CRASH_BOUNDARY " + boundary);
        System.out.flush();
        new CountDownLatch(1).await();
    }
}
