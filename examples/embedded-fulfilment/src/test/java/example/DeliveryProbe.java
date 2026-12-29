package example;

import io.zooglass.embedded.EmbeddedOutput;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Proxy;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.UUID;

/** Test JVM only. Halt inside the real worker without shutdown hooks or finally blocks. */
public final class DeliveryProbe {
    public static void main(String[] args) throws Exception {
        String config = Files.readString(Path.of(args[0]));
        Path directory = Path.of(args[1]);
        try (var db = Fulfilment.connect(directory);
                var runtime = Fulfilment.reopen(config, directory, db)) {
            var feed = runtime.output();
            switch (args[2]) {
                case "before", "after" -> {
                    for (int i = 1; i <= 3; i++) Fulfilment.deliverOne(feed, db);
                    var head = feed.peek().orElseThrow();
                    if (head.offset() != 4) throw new AssertionError(head);
                    Fulfilment.deliverOne(feed, interruptCommit(db, args[2]));
                    throw new AssertionError("Worker returned");
                }
                case "inspect" -> {
                    var state = feed.status();
                    System.out.println("cursor " + state.acknowledged() + " pending " + state.pendingRecords());
                    System.out.println(feed.peek().map(EmbeddedOutput.Change::json).orElse("empty"));
                }
                case "invalid" -> {
                    var first = feed.peek().orElseThrow();
                    var wrong = new EmbeddedOutput.Change(UUID.randomUUID(), 1, first.json());
                    refuse(db, wrong, "Unexpected feed");
                    refuse(db, new EmbeddedOutput.Change(first.feedId(), 2, first.json()), "Delivery gap");
                    Inbox.commitOnce(db, first);
                    refuse(db, new EmbeddedOutput.Change(first.feedId(), 1, first.json() + " "), "Conflicting delivery");
                    if (!feed.peek().orElseThrow().equals(first)) throw new AssertionError("Head moved");
                }
                default -> throw new IllegalArgumentException("Unknown probe");
            }
        }
    }

    private static void refuse(Connection db, EmbeddedOutput.Change change, String expected) throws SQLException {
        try {
            Inbox.commitOnce(db, change);
            throw new AssertionError("Accepted " + expected);
        } catch (SQLException error) {
            if (!expected.equals(error.getMessage())) throw error;
        }
    }

    private static Connection interruptCommit(Connection db, String boundary) {
        return (Connection) Proxy.newProxyInstance(DeliveryProbe.class.getClassLoader(),
                new Class<?>[]{Connection.class}, (proxy, method, args) -> {
                    boolean commit = method.getName().equals("commit");
                    if (commit && boundary.equals("before")) Runtime.getRuntime().halt(71);
                    try {
                        var result = method.invoke(db, args);
                        if (commit) Runtime.getRuntime().halt(72);
                        return result;
                    } catch (InvocationTargetException failure) {
                        throw failure.getCause();
                    }
                });
    }
}
