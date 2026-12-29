package example;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedOutput;
import io.zooglass.embedded.EmbeddedRuntime;

import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.List;
import java.util.UUID;

/** A producer and a returning worker sharing an embedded runtime, with two separate stores. */
public final class Fulfilment {
    static final EmbeddedOutput.Options LIMITS = new EmbeddedOutput.Options("fulfilment", 4096, 16_777_216, 65_536);

    public static void main(String[] args) throws Exception {
        if (args.length != 3 || !List.of("reserved", "unavailable", "drain").contains(args[0])) {
            throw new IllegalArgumentException("Expected reserved|unavailable|drain configuration.json directory");
        }
        var config = Files.readString(Path.of(args[1]));
        var directory = Path.of(args[2]);
        if ("drain".equals(args[0])) {
            try (var destination = connect(directory);
                    var owner = reopen(config, directory, destination)) {
                var output = owner.output();
                while (deliverOne(output, destination)) { /* drain to the current tail */ }
                System.out.println("Acknowledged through " + output.status().acknowledged());
            }
        } else {
            create(config, directory, args[0]);
        }
    }

    private static EmbeddedOptions storage(Path directory) {
        return EmbeddedOptions.sqlite(directory.resolve("views.sqlite"), 1);
    }

    static Connection connect(Path directory) throws SQLException {
        var file = directory.resolve("fulfilment.sqlite").toAbsolutePath();
        var connection = DriverManager.getConnection("jdbc:sqlite:" + file.toUri() + "?mode=rw");
        try {
            try (var statement = connection.createStatement()) {
                statement.execute("PRAGMA foreign_keys=ON");
                statement.execute("PRAGMA synchronous=FULL");
            }
            connection.setAutoCommit(false);
            return connection;
        } catch (SQLException problem) {
            connection.close();
            throw problem;
        }
    }

    static void create(String config, Path directory, String fourth) throws Exception {
        Files.createDirectory(directory);
        Files.createFile(directory.resolve("fulfilment.sqlite"));
        try (var owner = EmbeddedRuntime.createWithOutput(config, storage(directory), LIMITS);
                var destination = connect(directory)) {
            Inbox.initialise(destination, owner.output().status().feedId());
            publish(owner, "orders", 1, "open");
            publish(owner, "payments", 1, "paid");
            publish(owner, "inventory", 1, "held");
            publish(owner, "inventory", 2, fourth);
            publish(owner, "inventory", 3, "held");
            System.out.println("Pending revisions: " + owner.output().status().pendingRecords());
        }
    }

    static EmbeddedRuntime reopen(String config, Path directory, Connection destination) throws SQLException {
        UUID id = Inbox.feedId(destination);
        long last = Inbox.verifiedPosition(destination);
        destination.commit();
        var owner = EmbeddedRuntime.reopenWithOutput(config, storage(directory), LIMITS, id);
        var status = owner.output().status();
        // At most one destination commit can be awaiting acknowledgement in this serial worker.
        if (last != status.acknowledged() && (status.head() == null || last != status.head())) {
            owner.close();
            throw new SQLException("Destination and feed positions disagree");
        }
        return owner;
    }

    static boolean deliverOne(EmbeddedOutput output, Connection destination) throws SQLException {
        var pending = output.peek();
        if (pending.isEmpty()) return false;
        var change = pending.orElseThrow();
        String result = Inbox.commitOnce(destination, change);
        output.acknowledge(change.feedId(), change.offset());
        System.out.println(change.offset() + " " + result);
        return true;
    }

    private static void publish(EmbeddedRuntime owner, String source, int sequence, String state) {
        var receipt = owner.publish(publication(source, sequence, state));
        if (!"committed".equals(receipt.status()) || receipt.targets().size() != 1
                || !"accepted".equals(receipt.targets().getFirst().status())) {
            throw new IllegalStateException("Unexpected input decision: " + receipt);
        }
    }

    static String publication(String source, int sequence, String state) {
        return """
                {"sourceId":"%s","epoch":"v1","sourceEntityId":"order-42",
                 "publicationSequence":%d,"type":"updated","payload":{"state":"%s"}}
                """.formatted(source, sequence, state);
    }
}
