package io.zooglass.rabbitmq;

import com.rabbitmq.client.*;
import io.zooglass.rabbitmq.journal.Journal;
import java.lang.management.ManagementFactory;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Duration;
import java.util.Arrays;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import static io.zooglass.rabbitmq.DeliverySession.Reason;

/** Independent publisher/observer and real adapter channels on the pinned TLS broker. */
public final class BrokerSessionTest {
    private static final int BACKLOG = 3072;
    private static final AMQP.BasicProperties PERSISTENT = new AMQP.BasicProperties.Builder().deliveryMode(2).build();
    private static final Duration RECEIVE = Duration.ofSeconds(5);
    private final AdapterConfig config;
    private final Channel admin;
    private final AtomicBoolean returned = new AtomicBoolean();

    private BrokerSessionTest(AdapterConfig config, Channel admin) throws Exception {
        this.config = config;
        this.admin = admin;
        admin.confirmSelect();
        admin.addReturnListener(message -> returned.set(true));
    }

    private static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    private Connection connect() throws Exception { return connect(TrafficListener.NO_OP); }

    private Connection connect(TrafficListener traffic) throws Exception {
        var factory = BrokerSecurity.connectFactory(config, System.getenv());
        factory.setTrafficListener(traffic);
        var connection = factory.newConnection();
        try { BrokerSecurity.verifyConnection(config, connection); return connection; }
        catch (Exception failure) { connection.abort(1000); throw failure; }
    }

    private void publish(byte[] body, AMQP.BasicProperties props) throws Exception {
        admin.basicPublish(config.exchange(), "orders", true, props, body);
        confirmed();
    }

    private void confirmed() throws Exception {
        admin.waitForConfirmsOrDie(5000);
        require(!returned.get(), "Confirmed message was returned as unroutable");
    }

    private static byte[] bytes(String value) { return value.getBytes(StandardCharsets.UTF_8); }

    private void recreate() throws Exception {
        admin.queueDeclare(config.queue(), true, false, false, Map.of("x-queue-type", "quorum",
                "x-delivery-limit", -1, "x-max-length", config.queueLimits().messages(),
                "x-max-length-bytes", config.queueLimits().bytes(), "x-consumer-timeout", config.queueLimits().consumerTimeoutMs(),
                "x-overflow", "reject-publish"));
        admin.queueBind(config.queue(), config.exchange(), "orders");
    }

    private GetResponse observe(byte[] expected, boolean redelivered) throws Exception {
        long deadline = System.nanoTime() + RECEIVE.toNanos();
        do {
            var response = admin.basicGet(config.queue(), false);
            if (response != null) {
                require(Arrays.equals(response.getBody(), expected) && response.getEnvelope().isRedeliver() == redelivered,
                        "Observer received unexpected body or redelivery flag");
                admin.basicAck(response.getEnvelope().getDeliveryTag(), false);
                admin.basicQos(1); // An ordered RPC is solely a test fence.
                return response;
            }
            Thread.sleep(20);
        } while (System.nanoTime() < deadline);
        throw new AssertionError("Expected confirmed input was absent at the observer");
    }

    private static DeliverySession.Delivery receive(DeliverySession session, byte[] expected) throws Exception {
        var delivery = session.next(RECEIVE);
        require(delivery != null && Arrays.equals(delivery.body(), expected), "Missing or incorrect session delivery");
        return delivery;
    }

    private static void awaitStop(DeliverySession session, Reason reason, Duration timeout) throws Exception {
        long deadline = System.nanoTime() + timeout.toNanos();
        do {
            try { session.checkLive(); }
            catch (DeliverySession.Stopped stopped) {
                require(stopped.reason() == reason && stopped.bodyDigest() == null,
                        "Expected pre-callback/lifecycle stop " + reason + ", got " + stopped.reason());
                return;
            }
            Thread.sleep(50);
        } while (System.nanoTime() < deadline);
        throw new AssertionError("Session did not stop: " + reason);
    }

    private static void closeStopped(DeliverySession session, Reason reason) throws Exception {
        try { session.close(); }
        catch (DeliverySession.Stopped stopped) {
            require(stopped.reason() == reason, "Different terminal cause during close");
            return;
        }
        throw new AssertionError("Close lost terminal cause " + reason);
    }

    private void cancellationAndReuse() throws Exception {
        try (var connection = connect()) {
            Channel original = connection.createChannel();
            var old = DeliverySession.open(original, config);
            publish(bytes("first queue"), PERSISTENT);
            var earlier = receive(old, bytes("first queue"));
            require(earlier.tag() == 1, "Original first tag differs");

            admin.queueDelete(config.queue());
            awaitStop(old, Reason.CANCELLED, RECEIVE);
            require(original.isOpen(), "Queue deletion closed the channel; stale-open case untested");
            original.basicQos(1);
            try { old.acknowledge(earlier); throw new AssertionError("Cancelled session accepted a late completion"); }
            catch (DeliverySession.Stopped stopped) { require(stopped.reason() == Reason.CANCELLED, "Wrong late stop"); }
            closeStopped(old, Reason.CANCELLED);

            recreate();
            Channel replacement = connection.createChannel();
            try (var current = DeliverySession.open(replacement, config)) {
                publish(bytes("replacement queue"), PERSISTENT);
                require(receive(current, bytes("replacement queue")).tag() == earlier.tag(), "Replacement did not reuse tag 1");
                try { current.acknowledge(earlier); throw new AssertionError("Replacement accepted old tag authority"); }
                catch (IllegalStateException expected) { /* Programmatic misuse is refused before broker I/O. */ }
                replacement.basicQos(1);
            }
            observe(bytes("replacement queue"), true);
        }
        System.out.println("Broker cancellation left original channel live; replacement tag 1 retained its own unacked body");
    }

    /** The fresh-queue control observes the broker's basic.cancel independently of the local guard. */
    private void timeout(boolean freshQueue) throws Exception {
        try (var admission = TopologyAdmission.create(config, System.getenv())) {
            admission.verify();
        }
        var cancelled = new CountDownLatch(1);
        var traffic = new TrafficListener() {
            public void write(Command ignored) {}
            public void read(Command command) {
                if (command.getMethod() instanceof AMQP.Basic.Cancel) cancelled.countDown();
            }
        };
        try (var connection = connect(traffic)) {
            var channel = connection.createChannel();
            var session = DeliverySession.open(channel, config);
            long start = System.nanoTime();
            byte[] witness = bytes("timeout witness");
            publish(witness, PERSISTENT);
            var token = receive(session, witness);
            if (freshQueue) {
                require(cancelled.await(145, TimeUnit.SECONDS), "Fresh queue did not send basic.cancel on timeout");
                System.out.println("Observed broker basic.cancel on the fresh queue after "
                        + TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start) + " ms");
            }
            var stop = awaitTimeout(session);
            long elapsed = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start);
            require(channel.isOpen(), "Timeout unexpectedly closed the raw channel");
            if (stop.reason() == Reason.CANCELLED) {
                // The container enforces this deadline on its clock, while the JVM records elapsed time.
                require(elapsed >= config.queueLimits().consumerTimeoutMs() - 1000, "Unexpectedly early broker cancellation");
                require(cancelled.getCount() == 0 && stop.bodyDigest() == null, "Missing broker cancellation witness");
            } else {
                require(elapsed >= config.queueLimits().consumerTimeoutMs(), "Local delivery budget expired early");
                String digest = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(witness));
                require(stop.reason() == Reason.LOCAL_DELIVERY_TIMEOUT && digest.equals(stop.bodyDigest()),
                        "Local timeout lost its delivery witness");
            }
            try { session.acknowledge(token); throw new AssertionError("Timed-out token authorised ACK"); }
            catch (DeliverySession.Stopped stopped) { require(stopped.reason() == stop.reason(), "Wrong timeout cause"); }
            closeStopped(session, stop.reason());
            observe(witness, true);
            System.out.println((freshQueue ? "Fresh" : "Reused") + " queue refused the expired delivery with "
                    + stop.reason() + " after " + elapsed + " ms; observer recovered the original unacked body");
        }
    }

    private DeliverySession.Stopped awaitTimeout(DeliverySession session) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(config.queueLimits().consumerTimeoutMs())
                + RECEIVE.toNanos();
        do {
            try { session.checkLive(); }
            catch (DeliverySession.Stopped stopped) { return stopped; }
            Thread.sleep(25);
        } while (System.nanoTime() < deadline);
        throw new AssertionError("No terminal session reason within the delivery budget and polling allowance");
    }

    private void bodies() throws Exception {
        byte[] at = new byte[32768];
        byte[] over = new byte[32769];
        var connection = connect();
        try {
            Channel channel = connection.createChannel();
            var session = DeliverySession.open(channel, config);
            publish(at, PERSISTENT);
            session.acknowledge(receive(session, at));
            channel.basicQos(1);
            publish(over, PERSISTENT);
            awaitStop(session, Reason.BODY_LIMIT, RECEIVE);
            closeStopped(session, Reason.BODY_LIMIT);
        } finally { connection.abort(1000); }
        observe(over, true);
        System.out.println("Production reader accepted 32768 body bytes and retained the 32769-byte delivery unacked");
    }

    private static AMQP.BasicProperties headers(int paddingBytes) {
        return new AMQP.BasicProperties.Builder().deliveryMode(2).headers(Map.of("pad", new byte[paddingBytes])).build();
    }

    private void headers() throws Exception {
        byte[] body = bytes("header witness");
        publish(body, headers(0));
        var base = observe(body, false).getProps();
        // Measure the broker's returned properties, including any quorum metadata, using the 0-9-1
        // encoder. Independent observer messages establish both wire sizes before testing the reader.
        int exactPadding = 8192 - base.toFrame(1, body.length).size();
        require(exactPadding > 0, "Unexpected fixed header size");
        for (int size : List.of(8192, 8193)) {
            publish(body, headers(exactPadding + size - 8192));
            var witness = observe(body, false);
            require(witness.getProps().toFrame(1, body.length).size() == size, "Incorrect broker-side header fixture size");
        }
        var connection = connect();
        try {
            Channel channel = connection.createChannel();
            var session = DeliverySession.open(channel, config);
            publish(body, headers(exactPadding));
            session.acknowledge(receive(session, body));
            channel.basicQos(1);
            publish(body, headers(exactPadding + 1));
            awaitStop(session, Reason.FRAME_LIMIT, RECEIVE);
            closeStopped(session, Reason.FRAME_LIMIT);
        } finally { connection.abort(1000); }
        var retained = observe(body, true);
        require(retained.getProps().getHeaders().get("pad") instanceof byte[] pad && pad.length == exactPadding + 1,
                "Observer did not recover the original oversized application header");
        System.out.println("Production reader accepted an 8192-byte header frame; 8193-byte fixture remained unacked");
    }

    private static byte[] revision(int revision) {
        String prefix = "{\"entityId\":\"entity\",\"revision\":" + revision + ",\"payload\":{\"text\":\"";
        String suffix = "\"}}";
        return bytes(prefix + "x".repeat(32768 - prefix.length() - suffix.length()) + suffix);
    }

    private void backlog() throws Exception {
        admin.queueDelete(config.queue());
        recreate();
        for (int revision = 1; revision <= BACKLOG; revision++) {
            admin.basicPublish(config.exchange(), "orders", true, PERSISTENT, revision(revision));
            if (revision % 32 == 0) confirmed();
        }
        require(admin.queueDeclarePassive(config.queue()).getMessageCount() == BACKLOG, "Incomplete confirmed backlog");
        System.out.println("Confirmed " + BACKLOG + " distinct maximum-body revisions");
    }

    private void blockedOwner(Path directory) throws Exception {
        long heapLimit = Runtime.getRuntime().maxMemory();
        long inputBytes = (long) BACKLOG * 32768;
        require(heapLimit <= 64L * 1024 * 1024 && inputBytes > heapLimit, "Backlog must exceed the JVM heap cap");
        try (var journal = Journal.create(directory, config.digest(), config.limits())) { journal.status(); }
        var memory = ManagementFactory.getMemoryMXBean();
        long peak = 0;
        int observations = 0;
        try (var worker = Executors.newSingleThreadExecutor()) {
            var run = worker.submit(() -> {
                try { ConsumerRun.run(config, directory, 1, false); }
                catch (IllegalStateException refused) {
                    require("Publication unresolved; explicit held retry required".equals(refused.getMessage()),
                            "Unexpected stop during blocked publication");
                    return null;
                }
                throw new AssertionError("Blocked target produced successful delivery");
            });
            long deadline = System.nanoTime() + Duration.ofSeconds(45).toNanos();
            while (!run.isDone() && System.nanoTime() < deadline) {
                var state = admin.queueDeclarePassive(config.queue());
                if (state.getConsumerCount() == 1 && state.getMessageCount() == BACKLOG - 1) observations++;
                peak = Math.max(peak, memory.getHeapMemoryUsage().getUsed());
                Thread.sleep(200);
            }
            run.get(2, TimeUnit.SECONDS);
        }
        require(observations >= 10, "Did not observe a single blocked publication with the full remaining backlog ready");
        require(peak > 0 && peak <= heapLimit, "Invalid sampled heap measurement");
        require(admin.queueDeclarePassive(config.queue()).getMessageCount() == BACKLOG, "An unacknowledged input disappeared");
        try (var journal = Journal.open(directory, config.digest(), config.limits())) {
            var held = journal.pending().orElseThrow();
            String expectedDigest = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(revision(1)));
            require(journal.status().records() == 1 && journal.status().streams() == 1 && held.state().equals("held")
                    && held.receipt() == null && held.input().bodyDigest().equals(expectedDigest)
                    && held.input().publication().identity().publicationSequence() == 1,
                    "Blocked run did not retain exactly the first unresolved publication");
        }
        observe(revision(1), true);
        System.out.println("Blocked production owner: backlogBytes=" + inputBytes + " maxHeapBytes=" + heapLimit
                + " sampledPeakUsedBytes=" + peak + " oneUnackedObservations=" + observations);
    }

    public static void main(String[] args) throws Exception {
        var config = AdapterConfig.read(Path.of(args[0]));
        var factory = BrokerSecurity.connectFactory(config, System.getenv());
        factory.setUsername("fixture-admin");
        factory.setPassword(System.getenv("ZOOGLASS_RABBITMQ_TEST_ADMIN_PASSWORD"));
        factory.setRequestedFrameMax(131072);
        factory.setMaxInboundMessageBodySize(131073);
        try (var control = factory.newConnection(); var admin = control.createChannel()) {
            require(control.getFrameMax() == 131072, "Observer requires a wider negotiated frame limit");
            var test = new BrokerSessionTest(config, admin);
            switch (args[1]) {
                case "fresh-timeout" -> test.timeout(true);
                case "reused-timeout" -> test.timeout(false);
                case "lifecycle" -> { test.cancellationAndReuse(); test.bodies(); test.headers(); }
                case "backlog" -> test.backlog();
                case "heap" -> test.blockedOwner(Path.of(args[2]));
                default -> throw new IllegalArgumentException("Unknown test mode");
            }
        }
    }

}
