package io.zooglass.rabbitmq;

import io.zooglass.rabbitmq.journal.Journal;
import java.nio.file.Path;

/** Operator commands; all broker provisioning remains an explicit external operation. */
public final class RabbitInput {
    public static void main(String[] args) {
        if (args.length == 0 || !(args[0].equals("status") && args.length == 3
                || args[0].equals("init") && args.length == 5)) {
            System.err.println("Usage: status CONFIG JOURNAL | init CONFIG JOURNAL QUEUE_CONTINUITY TARGET_CONTINUITY");
            System.exit(1);
            return;
        }
        try {
            var config = AdapterConfig.read(Path.of(args[1]));
            var directory = Path.of(args[2]);
            switch (args[0]) {
                case "status" -> {
                    if (args.length != 3) throw new IllegalArgumentException("Status takes CONFIG JOURNAL");
                    try (var journal = Journal.open(directory, config.digest(), config.limits())) {
                        var status = journal.status();
                        // Deliberately omit retained bodies, receipts and credentials.
                        System.out.println("records=" + status.records() + " streams=" + status.streams()
                                + " reservedBytes=" + status.reservedBytes()
                                + " unresolved=" + (status.unresolvedState() == null ? "none" : status.unresolvedState())
                                + " stop=" + (status.stop() == null ? "none" : status.stop().reason()));
                    }
                }
                case "init" -> {
                    continuity(config, args);
                    try (var admission = TopologyAdmission.create(config, System.getenv());
                         var connection = BrokerSecurity.connectFactory(config, System.getenv()).newConnection()) {
                        BrokerSecurity.verifyConnection(config, connection);
                        admission.verify();
                        try (var channel = connection.createChannel()) {
                            if (channel.queueDeclarePassive(config.queue()).getConsumerCount() != 0)
                                throw new IllegalStateException("Queue already has a consumer");
                        }
                        try (var journal = Journal.create(directory, config.digest(), config.limits())) {
                            journal.status();
                        }
                    }
                    System.out.println("Initialised journal for explicitly confirmed queue and target continuity.");
                }
                default -> throw new IllegalArgumentException("Unsupported operator command");
            }
        } catch (Exception failure) {
            // Broker exceptions can contain endpoint/configuration details; never print them here.
            System.err.println("Adapter stopped without skipping input. Failure: " + failure.getClass().getSimpleName());
            System.exit(1);
        }
    }

    private static void continuity(AdapterConfig config, String[] args) {
        if (args.length != 5 || !config.queueContinuity().equals(args[3]) || !config.targetContinuity().equals(args[4]))
            throw new IllegalArgumentException("Explicitly confirm both configured continuity declarations");
    }
}
