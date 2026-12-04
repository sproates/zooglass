package io.zooglass.rabbitmq;

import io.zooglass.client.PreparedPublication;
import io.zooglass.client.Receipt;
import io.zooglass.rabbitmq.journal.Journal;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.sql.DriverManager;
import java.util.*;
import java.util.concurrent.*;
import static io.zooglass.rabbitmq.journal.Journal.*;

/** Real SQLite, independent literal publications/receipts and child-process ownership/death. */
public final class FoundationTest {
    static final String CONFIG = "a".repeat(64);
    static final Limits LIMITS = new Limits(20, 1024 * 1024, 2048, 10);
    static final InputMapping.Source SOURCE = new InputMapping.Source("payments", "epoch", "payment",
            List.of(new InputMapping.RequiredField("orders", "payment")));

    private static void require(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }
    interface Checked { void run() throws Exception; }
    private static void refuses(Checked work, String message) throws Exception {
        try { work.run(); } catch (IllegalArgumentException | IllegalStateException | java.io.IOException expected) { return; }
        throw new AssertionError(message);
    }
    private static byte[] bytes(String text) { return text.getBytes(StandardCharsets.UTF_8); }
    static Input input(String entity, long revision) {
        return InputMapping.translate(SOURCE, bytes("{\"entityId\":\"" + entity + "\",\"revision\":" + revision
                + ",\"payload\":{\"amount\":9007199254740993,\"decimal\":1.00000000000000000001}}"));
    }
    static Receipt receipt(Input input, String status, String reason, String field) {
        var id = input.publication().identity();
        return Receipt.parse("""
                {"status":"%s","reason":"%s","stream":{"sourceId":"payments","epoch":"epoch","sourceEntityId":"%s"},
                "publicationSequence":%d,"version":1,"changedViews":[],"targets":[{"viewId":"orders","entityId":"%s",
                "status":"accepted","reason":null,"changedFields":[],"fields":[{"field":"%s",
                "status":"accepted","reason":null,"changed":false}]}]}
                """.formatted(status, reason, id.sourceEntityId(), id.publicationSequence(),
                        id.sourceEntityId(), field), id, 4096);
    }
    static Receipt accepted(Input input) { return receipt(input, "committed", "sqlite", "payment"); }

    private static void mapping() throws Exception {
        var max = input("A", 9007199254740991L);
        require(max.publication().identity().publicationSequence() == 9007199254740991L, "Revision rounded");
        require(max.publication().text().contains("9007199254740993")
                && max.publication().text().contains("1.00000000000000000001"), "Payload numbers changed");
        String valid = "{\"entityId\":\"A\",\"revision\":1,\"payload\":{}}";
        for (String revision : List.of("0", "-1", "9007199254740992", "9223372036854775808", "1.0", "1e0", "\"1\"", "null"))
            refuses(() -> InputMapping.translate(SOURCE, bytes(valid.replace("\"revision\":1", "\"revision\":" + revision))),
                    "Accepted invalid revision " + revision);
        for (String invalid : List.of(valid + "{}", valid.replace("\"A\"", "null"),
                valid.replace("\"payload\":{}", "\"payload\":[]"),
                valid.replace("\"payload\":{}", "\"extra\":0"),
                valid.replace("\"payload\":{}", "\"payload\":{\"x\":1,\"x\":2}"),
                valid.replace("\"revision\":1", "\"revision\":1,\"revision\":2")))
            refuses(() -> InputMapping.translate(SOURCE, bytes(invalid)), "Accepted invalid producer envelope");
        refuses(() -> InputMapping.translate(SOURCE, new byte[]{(byte)0xc0, (byte)0xaf}), "Accepted malformed UTF-8");
        refuses(() -> InputMapping.translate(SOURCE, new byte[32769]), "Accepted oversized body");
        String padded = valid + " ".repeat(32768 - bytes(valid).length);
        require(InputMapping.translate(SOURCE, bytes(padded)).publication().identity().publicationSequence() == 1,
                "Rejected exact body limit");
        require(!InputMapping.translate(SOURCE, bytes(valid)).bodyDigest().equals(
                InputMapping.translate(SOURCE, bytes(valid + " ")).bodyDigest()), "Original body digest normalised");
        System.out.println("Mapping boundaries passed");
    }

    private static void lifetime(Path root) throws Exception {
        Input a = input("A", 7);
        try (var journal = Journal.create(root, CONFIG, LIMITS)) {
            require(journal.admit(a).state().equals("pending"), "Intent not pending");
            refuses(() -> journal.admit(input("B", 1)), "Admitted second unresolved");
            refuses(() -> journal.resolve(a, receipt(a, "applied", "memory", "payment")), "Memory receipt resolved");
            refuses(() -> journal.resolve(a, receipt(a, "committed", "sqlite", "other")), "Missing target resolved");
            String rejection = accepted(a).raw().replace("\"status\":\"accepted\"", "\"status\":\"rejected\"")
                    .replace("\"reason\":null", "\"reason\":\"behindWatermark\"");
            Receipt rejected = Receipt.parse(rejection, a.publication().identity(), 4096);
            refuses(() -> journal.resolve(a, rejected), "Rejected required target resolved");
            refuses(() -> journal.resolve(a, accepted(input("B", 7))), "Wrong identity resolved");
            journal.hold(a, "target-refusal", receipt(a, "committed", "sqlite", "other"));
        }
        try (var journal = Journal.open(root, CONFIG, LIMITS)) {
            require(journal.pending().orElseThrow().state().equals("held"), "Held state lost");
            require(journal.retryHeld().input().publication().text().equals(a.publication().text()), "Retry bytes changed");
            journal.resolve(a, accepted(a));
            var lower = input("A", 3); journal.admit(lower); journal.resolve(lower, accepted(lower));
            var other = input("B", 100); journal.admit(other); journal.resolve(other, accepted(other));
            require(journal.status().streams() == 2 && journal.status().records() == 3, "Stream/revision accounting");
            require(journal.admit(a).state().equals("resolved"), "Resolved duplicate not recognised");
            var conflicting = new Input("b".repeat(64), a.publication(), a.required());
            refuses(() -> journal.admit(conflicting), "Conflict did not stop");
            require(journal.status().stop().reason().equals("conflicting-identity"), "Conflict stop not committed");
        }
        try (var journal = Journal.open(root, CONFIG, LIMITS)) {
            require(journal.status().stop() != null, "Stop lost at restart");
            refuses(() -> journal.admit(input("C", 1)), "Later redelivery bypassed stop");
            journal.resumeIntake();
            var retained = journal.retained(a.publication().identity(), a.bodyDigest()).orElseThrow();
            require(retained.receipt().equals(accepted(a).raw()), "Conflict overwrote original receipt");
        }
        refuses(() -> Journal.open(root, "c".repeat(64), LIMITS), "Changed configuration opened");
        refuses(() -> Journal.create(root, CONFIG, LIMITS), "Init overwrote existing journal");
        System.out.println("Durable identity, held retry and conflict stop passed");
    }

    private static void quotas(Path root) throws Exception {
        Input a = input("A", 1);
        Limits full = new Limits(1, 8192, 2048, 1);
        try (var journal = Journal.create(root, CONFIG, full)) { journal.admit(a); }
        try (var journal = Journal.open(root, CONFIG, full)) {
            journal.resolve(journal.pending().orElseThrow().input(), accepted(a));
            require(journal.admit(a).state().equals("resolved"), "Full journal blocked known duplicate");
            refuses(() -> journal.admit(input("B", 1)), "Full journal admitted input");
            require(journal.status().streams() == 1, "Capacity refusal leaked stream binding");
            require(journal.status().stop().reason().equals("record-capacity"), "Quota stop not atomic");
            journal.stopIntake("poison", "d".repeat(64));
            require(journal.status().stop() != null, "Full journal could not persist intake stop");
        }
        try (var journal = Journal.create(root.resolveSibling("byte-full"), CONFIG, new Limits(2, 512, 1, 2))) {
            refuses(() -> journal.admit(a), "Byte quota admitted input");
            require(journal.status().records() == 0 && journal.status().streams() == 0, "Failed admission leaked state");
            require(journal.status().stop().reason().equals("byte-capacity"), "Byte stop not atomic");
        }
        System.out.println("Finite capacity and full-journal recovery passed");
    }

    private static Process child(String operation, Path root) throws Exception {
        return new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
                "--enable-native-access=ALL-UNNAMED", "-cp", System.getProperty("java.class.path"), FoundationTest.class.getName(),
                operation, root.toString()).inheritIO().start();
    }
    private static void expectExit(Process process, int expected, String message) throws Exception {
        try {
            require(process.waitFor(10, TimeUnit.SECONDS) && process.exitValue() == expected, message);
        } finally {
            if (process.isAlive()) { process.destroyForcibly(); process.waitFor(5, TimeUnit.SECONDS); }
        }
    }

    private static void ownershipAndDeath(Path root) throws Exception {
        try (var journal = Journal.create(root, CONFIG, LIMITS)) {
            refuses(() -> Journal.open(root, CONFIG, LIMITS), "Second local owner allowed");
            Process contender = child("contend", root);
            expectExit(contender, 0, "Cross-process lock escaped");
        }
        for (String stage : List.of("pending", "resolved")) {
            Path path = root.resolveSibling("death-" + stage);
            Process writer = child(stage, path);
            expectExit(writer, 17, "Death witness not reached");
            try (var journal = Journal.open(path, CONFIG, LIMITS)) {
                Input expected = input("A", 1);
                require(journal.retained(expected.publication().identity(), expected.bodyDigest())
                        .orElseThrow().state().equals(stage), "State lost after process halt");
            }
        }
        System.out.println("Process ownership and abrupt death passed");
    }

    public static void main(String[] args) throws Exception {
        if (args.length == 2) {
            Path path = Path.of(args[1]);
            if (args[0].equals("contend")) {
                refuses(() -> Journal.open(path, CONFIG, LIMITS), "Contender acquired journal"); return;
            }
            var journal = Journal.create(path, CONFIG, LIMITS);
            var input = input("A", 1);
            journal.admit(input);
            if (args[0].equals("resolved")) journal.resolve(input, accepted(input));
            Runtime.getRuntime().halt(17);
        }
        Path root = Files.createTempDirectory("rabbit-foundation-");
        try {
            mapping(); lifetime(root.resolve("lifetime")); quotas(root.resolve("capacity"));
            ownershipAndDeath(root.resolve("ownership"));
            JournalFaultTest.verify(root);
            System.out.println("RabbitMQ foundation contract passed");
        } finally {
            try (var paths = Files.walk(root)) {
                for (var path : paths.sorted(Comparator.reverseOrder()).toList()) Files.delete(path);
            }
        }
    }
}
