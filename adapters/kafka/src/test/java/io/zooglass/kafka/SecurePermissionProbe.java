package io.zooglass.kafka;

import io.zooglass.kafka.journal.Journal;
import java.time.Duration;
import org.apache.kafka.common.errors.GroupAuthorizationException;
import org.apache.kafka.common.errors.SaslAuthenticationException;
import org.apache.kafka.common.errors.SslAuthenticationException;
import org.apache.kafka.common.errors.TopicAuthorizationException;

/** Witness the broker's actual refusal with the adapter's own Admin/consumer settings. */
public final class SecurePermissionProbe {
    public static void main(String[] args) throws Exception {
        var config = AdapterConfig.read(java.nio.file.Path.of(args[0]));
        String check = args[1];
        if (check.equals("certificate")) {
            try {
                config.brokerSecurity().properties();
            } catch (IllegalArgumentException | java.security.cert.CertificateExpiredException rejected) {
                System.out.println("denied certificate");
                return;
            }
            throw new AssertionError("Invalid trust material admitted");
        }
        Class<? extends Exception> expected = switch (check) {
            case "tls" -> SslAuthenticationException.class;
            case "sasl" -> SaslAuthenticationException.class;
            case "describe" -> TopicAuthorizationException.class;
            case "commit" -> GroupAuthorizationException.class;
            default -> throw new IllegalArgumentException("Unknown probe");
        };
        // ACL updates propagate asynchronously. Any still-authorized commit writes the existing value.
        long deadline = System.nanoTime() + Duration.ofSeconds(15).toNanos();
        do {
            boolean denied;
            if (check.equals("commit")) {
                try (var broker = new Broker(config)) {
                    var partition = new Journal.Partition(config.topics().getFirst().name(), 0);
                    var saved = Broker.position(broker.observed(partition));
                    if (saved.offset() != Long.parseLong(args[2])) throw new AssertionError("Unexpected starting checkpoint");
                    denied = refused(expected, () -> broker.commit(partition, saved));
                }
            } else {
                denied = refused(expected, () -> { try (var broker = new Broker(config)) { /* verify metadata */ } });
            }
            if (denied) { System.out.println("denied " + check); return; }
            Thread.sleep(50);
        } while (System.nanoTime() < deadline);
        throw new AssertionError("Expected broker refusal was not observed");
    }

    @FunctionalInterface
    private interface Request { void send() throws Exception; }

    private static boolean refused(Class<? extends Exception> expected, Request request) throws Exception {
        try {
            request.send();
            return false;
        } catch (Exception error) {
            for (Throwable cause = error; cause != null; cause = cause.getCause()) {
                if (expected.isInstance(cause)) return true;
            }
            throw new AssertionError("Unexpected failure category: " + error.getClass().getSimpleName());
        }
    }
}
