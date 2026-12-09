package example;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.ViewRegistrationResult;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.Duration;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ArrayNode;

/** Ordinary consumer: public API only; retains pending intent across separate JVM runs. */
public final class EmbeddedRegistration {
    private static final JsonMapper JSON = new JsonMapper();
    private static final String CONFIG = """
            {"contractVersion":2,"storage":"sqlite","maxStreams":10,"identityWindow":10,
             "maxHistoryEntries":3,"sources":[{"id":"feed","epoch":"v1"}],"views":[
             {"id":"original","fields":{"value":{"sourceId":"feed","type":"reading","mode":"latestBySequence"}}}]}
            """;
    private static final String ADDITION = """
            {"id":"added","fields":{"value":{"sourceId":"feed","type":"reading","mode":"latestBySequence"}}}
            """;

    public static void main(String[] args) throws Exception {
        if (args.length != 2) throw new IllegalArgumentException("Expected NEW_DIRECTORY create|reopen");
        Path directory = Path.of(args[0]);
        switch (args[1]) {
            case "create" -> create(directory);
            case "reopen" -> reopen(directory);
            default -> throw new IllegalArgumentException("Expected create or reopen");
        }
        System.out.println("Registration consumer " + args[1] + ": passed");
    }

    private static void create(Path directory) throws Exception {
        Files.createDirectory(directory); // Refuse to replace another run's files.
        saveNew(directory.resolve("catalogue.json"), CONFIG);
        try (var runtime = EmbeddedRuntime.open(CONFIG, EmbeddedOptions.sqlite(directory.resolve("views.sqlite"), 1))) {
            check(runtime.publish(input(1)).version() == 1L, "initial publication");
            saveNew(directory.resolve("pending-view.json"), ADDITION);
            check(runtime.registerView(ADDITION) == ViewRegistrationResult.REGISTERED, "new definition");
            check(runtime.registerView(ADDITION) == ViewRegistrationResult.UNCHANGED, "identical retry");
            try (var reader = runtime.subscribe("added", "item")) {
                var baseline = reader.next(Duration.ZERO).orElseThrow();
                check(JSON.readTree(baseline.json()).path("data").isEmpty(), "no backfill");
                check(runtime.publish(input(1)).status().equals("duplicate"), "retained duplicate");
                check(reader.next(Duration.ZERO).isEmpty(), "duplicate creates no update");
                runtime.publish(input(2));
                check(JSON.readTree(reader.next(Duration.ZERO).orElseThrow().json())
                        .at("/data/value/number").intValue() == 2, "new input populates view");
            }
        }
        // Deliberately leave accepted intent pending: the next process demonstrates recovery
        // when registration succeeded but catalogue promotion has not been recorded yet.
    }

    private static void reopen(Path directory) throws Exception {
        Path database = directory.resolve("views.sqlite");
        if (!Files.isRegularFile(database)) throw new IllegalArgumentException("Existing database required");
        var catalogue = JSON.readTree(Files.readString(directory.resolve("catalogue.json")));
        String intent = Files.readString(directory.resolve("pending-view.json"));
        ((ArrayNode) catalogue.path("views")).add(JSON.readTree(intent));
        String expanded = JSON.writeValueAsString(catalogue);
        try (var runtime = EmbeddedRuntime.open(expanded, EmbeddedOptions.sqlite(database, 1))) {
            check(runtime.registerView(intent) == ViewRegistrationResult.UNCHANGED, "recovered definition");
            check(JSON.readTree(runtime.snapshot("added", "item").orElseThrow().json())
                    .at("/data/value/number").intValue() == 2, "recovered data before retry");
            check(runtime.publish(input(2)).status().equals("duplicate"), "recovered receipt");
        }
        // Retain originals for inspection; a real host atomically promotes its catalogue
        // before clearing pending intent. This example does not claim power-loss safety.
        saveNew(directory.resolve("recovered-catalogue.json"), expanded);
    }

    private static String input(int sequence) {
        return """
                {"sourceId":"feed","epoch":"v1","sourceEntityId":"item","publicationSequence":%d,
                 "type":"reading","payload":{"number":%d}}
                """.formatted(sequence, sequence);
    }

    private static void saveNew(Path path, String content) throws Exception {
        try (var file = FileChannel.open(path, StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE)) {
            var bytes = ByteBuffer.wrap(content.getBytes(java.nio.charset.StandardCharsets.UTF_8));
            while (bytes.hasRemaining()) file.write(bytes);
            file.force(true);
        }
    }

    private static void check(boolean condition, String description) {
        if (!condition) throw new AssertionError(description);
    }
}
