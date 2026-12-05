package io.zooglass.rabbitmq;

import io.zooglass.rabbitmq.journal.Journal;
import java.nio.file.Path;

/** Operator commands; all broker provisioning remains an explicit external operation. */
public final class RabbitInput {
    public static void main(String[] args) {
        if (args.length == 0 || !(args[0].equals("status") && args.length == 3
                || java.util.Set.of("init", "resume").contains(args[0]) && args.length == 5
                || java.util.Set.of("run", "retry").contains(args[0]) && args.length == 6)) {
            System.err.println("Usage: status CONFIG JOURNAL | init|resume CONFIG JOURNAL QUEUE_CONTINUITY TARGET_CONTINUITY | run|retry CONFIG JOURNAL QUEUE_CONTINUITY TARGET_CONTINUITY MAX_DELIVERIES");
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
                    verifyBroker(config);
                    try (var journal = Journal.create(directory, config.digest(), config.limits())) { journal.status(); }
                    System.out.println("Initialised journal for explicitly confirmed queue and target continuity.");
                }
                case "resume" -> {
                    continuity(config, args);
                    // Own the journal throughout reconciliation so an earlier observation cannot clear a newer stop.
                    try (var journal = Journal.open(directory, config.digest(), config.limits())) {
                        if (journal.status().stop() == null) throw new IllegalStateException("No intake stop to resume");
                        verifyBroker(config);
                        journal.resumeIntake();
                    }
                    System.out.println("Resumed intake after explicitly confirmed continuity and broker checks.");
                }
                case "run", "retry" -> {
                    continuity(config, args);
                    int maximum = Integer.parseInt(args[5]);
                    if (maximum < 1 || maximum > 1000) throw new IllegalArgumentException("MAX_DELIVERIES must be 1..1000");
                    ConsumerRun.run(config, directory, maximum, args[0].equals("retry"));
                }
                default -> throw new IllegalArgumentException("Unsupported operator command");
            }
        } catch (Exception failure) {
            // Broker exceptions can contain endpoint/configuration details; never print them here.
            System.err.println("Adapter stopped without skipping input. Failure: " + failure.getClass().getSimpleName());
            System.exit(1);
        }
    }

    private static void verifyBroker(AdapterConfig config) throws Exception {
        try (var admission = TopologyAdmission.create(config, System.getenv());
             var connection = BrokerSecurity.connectFactory(config, System.getenv()).newConnection()) {
            BrokerSecurity.verifyConnection(config, connection);
            admission.verify();
            try (var channel = connection.createChannel()) {
                if (channel.queueDeclarePassive(config.queue()).getConsumerCount() != 0)
                    throw new IllegalStateException("Queue already has a consumer");
            }
        }
    }

    private static void continuity(AdapterConfig config, String[] args) {
        if (!config.queueContinuity().equals(args[3]) || !config.targetContinuity().equals(args[4]))
            throw new IllegalArgumentException("Explicitly confirm both configured continuity declarations");
    }
}
