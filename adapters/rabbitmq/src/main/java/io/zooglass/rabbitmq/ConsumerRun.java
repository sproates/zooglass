package io.zooglass.rabbitmq;

import com.rabbitmq.client.Channel;
import io.zooglass.client.Producer;
import io.zooglass.client.ProducerSettings;
import io.zooglass.rabbitmq.journal.Journal;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Duration;
import java.util.HexFormat;

/** One finite, sole-owner run. Only durable journal evidence can authorise a delivery acknowledgement. */
final class ConsumerRun {
    static void run(AdapterConfig config, Path directory, int maximum, boolean retry) throws Exception {
        var settings = new ProducerSettings(config.origin(), System.getenv("ZOOGLASS_OPERATOR_TOKEN"),
                InputMapping.PUBLICATION_BYTES, config.limits().receiptBytes(), 3, 5000, 30000);
        try (var journal = Journal.open(directory, config.digest(), config.limits());
             var admission = TopologyAdmission.create(config, System.getenv());
             var connection = BrokerSecurity.connectFactory(config, System.getenv()).newConnection();
             var producer = new Producer(settings)) {
            try { BrokerSecurity.verifyConnection(config, connection); }
            catch (IllegalStateException mismatch) {
                journal.stopIntake("broker-identity-refused", null);
                throw mismatch;
            }
            var channel = connection.createChannel();
            // No subscription exists while recovering a previous publication, even if a new delivery is ready.
            verifyStartup(admission, channel, config, journal);
            if (retry) journal.retryHeld();
            var pending = journal.pending();
            if (pending.isPresent()) {
                if (!pending.get().state().equals("pending"))
                    throw new IllegalStateException("Held input requires explicit retry");
                PublicationRecovery.resolve(journal, producer, pending.get().input());
            }
            verifyStartup(admission, channel, config, journal);
            int resolved = 0;
            try (var session = DeliverySession.open(channel, config)) {
                long end = System.nanoTime() + Duration.ofSeconds(60).toNanos();
                long idle = System.nanoTime() + Duration.ofSeconds(5).toNanos();
                while (resolved < maximum && System.nanoTime() - end < 0) {
                    var delivery = session.next(Duration.ofMillis(250));
                    if (delivery == null) {
                        if (System.nanoTime() - idle >= 0) break;
                        continue;
                    }
                    verify(admission, channel, config, session, journal);
                    Journal.Entry entry = admit(config, journal, delivery.body());
                    if (entry.state().equals("pending")) PublicationRecovery.resolve(journal, producer, entry.input());
                    else if (!entry.state().equals("resolved")) throw new IllegalStateException("Held input requires explicit retry");
                    verify(admission, channel, config, session, journal);
                    session.acknowledge(delivery);
                    resolved++;
                    idle = System.nanoTime() + Duration.ofSeconds(5).toNanos();
                }
                session.checkLive();
            } catch (Exception failure) {
                // close() may discover cancellation while a primary publication failure is unwinding.
                if (failure instanceof DeliverySession.Stopped stopped)
                    journal.stopIntake(stopped.reason().name(), stopped.bodyDigest());
                for (Throwable suppressed : failure.getSuppressed())
                    if (suppressed instanceof DeliverySession.Stopped stopped)
                        journal.stopIntake(stopped.reason().name(), stopped.bodyDigest());
                throw failure;
            }
            System.out.println("Resolved " + resolved + " delivery episodes; individual acknowledgements attempted.");
        }
    }

    private static void verifyStartup(TopologyAdmission admission, Channel channel, AdapterConfig config,
                                      Journal journal) throws Exception {
        try {
            admission.verify();
            requireConsumers(channel, config, 0);
        } catch (Exception refused) {
            journal.stopIntake("broker-admission-refused", null);
            throw refused;
        }
    }

    private static Journal.Entry admit(AdapterConfig config, Journal journal, byte[] body) throws Exception {
        InputMapping.Envelope envelope;
        try { envelope = InputMapping.inspect(config.source(), body); }
        catch (IllegalArgumentException invalid) {
            journal.stopIntake("invalid-body", digest(body));
            throw invalid;
        }
        var retained = journal.retained(envelope.identity(), envelope.bodyDigest());
        if (retained.isPresent()) return retained.get();
        Journal.Input input;
        try { input = InputMapping.translate(config.source(), envelope); }
        catch (IllegalArgumentException invalid) {
            journal.stopIntake("invalid-translation", envelope.bodyDigest());
            throw invalid;
        }
        return journal.admit(input);
    }

    private static void verify(TopologyAdmission admission, Channel channel, AdapterConfig config,
                               DeliverySession session, Journal journal) throws Exception {
        session.checkLive();
        try {
            admission.verify();
            requireConsumers(channel, config, 1);
        } catch (Exception refused) {
            journal.stopIntake("broker-admission-refused", null);
            throw refused;
        }
        session.checkLive();
    }

    private static void requireConsumers(Channel channel, AdapterConfig config, int expected) throws Exception {
        if (channel.queueDeclarePassive(config.queue()).getConsumerCount() != expected)
            throw new IllegalStateException("Dedicated queue consumer count differs");
    }

    private static String digest(byte[] bytes) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
    }
    private ConsumerRun() {}
}
