package example;

import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.EmbeddedSnapshot;
import io.zooglass.embedded.EmbeddedSubscription;
import io.zooglass.embedded.PublicationReceipt;
import io.zooglass.embedded.PublicationReceipt.Field;
import io.zooglass.embedded.PublicationReceipt.Target;
import io.zooglass.embedded.SubscriptionClosedException;

import tools.jackson.core.StreamReadFeature;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.json.JsonMapper;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;

/** One application owns the runtime, its local database and its subscription handles. */
public final class EmbeddedOrders {
    private static final JsonMapper JSON = JsonMapper.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .enable(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
            .build();

    public static void main(String[] args) throws Exception {
        if (args.length != 3) {
            throw new IllegalArgumentException("Expected configuration.json publications.json NEW_DATABASE");
        }
        String configuration = Files.readString(Path.of(args[0]));
        var publications = JSON.readTree(Files.readString(Path.of(args[1])));
        check(publications.isArray() && publications.size() == 3, "Expected the three example publications");
        // Encode each input once. Retries use the very same publication strings.
        var inputs = new ArrayList<String>();
        for (var publication : publications) inputs.add(JSON.writeValueAsString(publication));

        // Atomically refuse an existing database. Only this run reopens the file it created.
        var options = EmbeddedOptions.sqlite(Path.of(args[2]), 1);
        Files.createFile(options.database());
        List<PublicationReceipt> originals;
        try (var runtime = EmbeddedRuntime.open(configuration, options)) {
            originals = publishOrders(runtime, inputs);
        }

        try (var recovered = EmbeddedRuntime.open(configuration, options)) {
            verifyViews(recovered);
            for (int i = 0; i < inputs.size(); i++) {
                var retry = recovered.publish(inputs.get(i));
                var original = originals.get(i);
                check("duplicate".equals(retry.status()) && "alreadyCommitted".equals(retry.reason())
                                && original.stream().equals(retry.stream())
                                && original.publicationSequence().equals(retry.publicationSequence())
                                && original.version().equals(retry.version())
                                && original.targets().equals(retry.targets()) && retry.changedViews().isEmpty(),
                        "Retry did not retain the original receipt for input " + (i + 1));
                System.out.printf("Reopened SQLite: %s duplicate at v%d%n",
                        retry.stream().sourceEntityId(), retry.version());
            }
            verifyViews(recovered);
        }
        System.out.println("Embedded orders passed");
    }

    private static List<PublicationReceipt> publishOrders(EmbeddedRuntime runtime, List<String> inputs)
            throws InterruptedException {
        PublicationReceipt order;
        PublicationReceipt payment;
        // Leave the baseline unread. The order fills the second slot and the payment overflows it.
        try (var slow = runtime.subscribe("summary", "order-100")) {
            order = runtime.publish(inputs.get(0));
            committed(order, 1, accepted("summary", "order-100", "order", List.of()));
            var pending = runtime.snapshot("summary", "order-100").orElseThrow();
            var envelope = JSON.readTree(pending.json());
            check(pending.version() == 1 && "waiting".equals(envelope.at("/status/publication").stringValue())
                            && envelope.at("/status/missingRequiredFields").equals(JSON.readTree("[\"payment\"]"))
                            && envelope.path("data").equals(JSON.readTree("{}")),
                    "The order should be held until payment arrives");
            System.out.println("summary/order-100 v1 waiting for payment");

            payment = runtime.publish(inputs.get(1));
            committed(payment, 2,
                    accepted("summary", "order-100", "payment", List.of("order", "payment")),
                    accepted("payment-details", "payment-500", "payment", List.of("payment")));
            expectOverflow(slow);
        }

        try (var current = runtime.subscribe("summary", "order-100")) {
            verifySummary(current.next(Duration.ZERO).orElseThrow());
            System.out.println("Resubscribed: summary/order-100 v2 ready, total 19.95, paid 19.95");

            // The payment has its own detail view, even though it cannot contribute to this order.
            var unmapped = runtime.publish(inputs.get(2));
            committed(unmapped, 3,
                    new Target("summary", null, "rejected", "unknownEntityMapping", List.of(), List.of()),
                    accepted("payment-details", "unmapped-payment", "payment", List.of("payment")));
            check(current.next(Duration.ZERO).isEmpty(), "An unmapped payment changed the summary");
            verifyViews(runtime);
            return List.of(order, payment, unmapped);
        }
    }

    private static void expectOverflow(EmbeddedSubscription slow) throws InterruptedException {
        try {
            slow.next(Duration.ZERO);
            throw new IllegalStateException("Expected the two-item queue to overflow");
        } catch (SubscriptionClosedException closed) {
            if (closed.reason() != SubscriptionClosedException.Reason.OVERFLOW) throw closed;
            System.out.println("Slow subscription closed: OVERFLOW");
        }
    }

    private static Target accepted(String view, String entity, String field, List<String> changed) {
        return new Target(view, entity, "accepted", null, changed,
                List.of(new Field(field, "accepted", null, changed.contains(field))));
    }

    private static void committed(PublicationReceipt receipt, long version, Target... expected) {
        check("committed".equals(receipt.status()) && receipt.version() == version,
                "Expected a SQLite commit at v" + version);
        check(List.of(expected).equals(receipt.targets()), "Unexpected target outcomes at v" + version);
        System.out.printf("%s committed at v%d%n", receipt.stream().sourceEntityId(), version);
        for (var target : receipt.targets()) {
            String reason = target.reason() == null ? "" : " (" + target.reason() + ")";
            System.out.printf("  %s %s%s%n", target.viewId(), target.status(), reason);
        }
    }

    private static void verifyViews(EmbeddedRuntime runtime) {
        verifySummary(runtime.snapshot("summary", "order-100").orElseThrow());
        var detail = runtime.snapshot("payment-details", "unmapped-payment").orElseThrow();
        check(detail.version() == 3 && JSON.readTree(detail.json()).path("data")
                        .equals(JSON.readTree("{\"payment\":{\"paid\":7}}")),
                "Missing independent payment detail");
    }

    private static void verifySummary(EmbeddedSnapshot summary) {
        var envelope = JSON.readTree(summary.json());
        check(summary.version() == 2 && "ready".equals(envelope.at("/status/publication").stringValue())
                        && "payment-500".equals(envelope.at("/provenance/payment/sourceEntityId").stringValue())
                        && envelope.path("data").equals(JSON.readTree("""
                            {"order":{"total":19.95},"payment":{"paid":19.95}}
                            """)),
                "Unexpected order summary");
    }

    private static void check(boolean condition, String message) {
        if (!condition) throw new IllegalStateException(message);
    }
}
