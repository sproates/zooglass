package io.zooglass.kafka;

import java.io.ByteArrayInputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.util.HexFormat;
import java.util.Map;

/** One authenticated broker profile. Secrets are resolved separately from journal identity. */
public record BrokerSecurity(String protocol, String mechanism, String principal, String caSha256) {
    public BrokerSecurity {
        if (!"SASL_SSL".equals(protocol) || !"SCRAM-SHA-256".equals(mechanism))
            throw new IllegalArgumentException("Supported secure profile is SASL_SSL with SCRAM-SHA-256");
        if (principal == null || principal.isBlank() || principal.length() > 256 || !scalarCredential(principal))
            throw new IllegalArgumentException("Invalid Kafka principal");
        if (caSha256 == null || !caSha256.matches("[0-9a-f]{64}"))
            throw new IllegalArgumentException("Declare the Kafka CA certificate SHA-256");
    }

    Map<String, Object> properties() throws Exception { return properties(System.getenv()); }

    Map<String, Object> properties(Map<String, String> environment) throws Exception {
        String password = environment.get("ZOOGLASS_KAFKA_PASSWORD");
        String certificateFile = environment.get("ZOOGLASS_KAFKA_CA_FILE");
        if (password == null || password.isEmpty() || password.length() > 4096 || !scalarCredential(password))
            throw new IllegalArgumentException("Supply a bounded Kafka password through ZOOGLASS_KAFKA_PASSWORD");
        if (certificateFile == null || !Path.of(certificateFile).isAbsolute())
            throw new IllegalArgumentException("ZOOGLASS_KAFKA_CA_FILE must name an absolute PEM certificate path");
        String pem;
        try (var input = Files.newInputStream(Path.of(certificateFile))) {
            byte[] bytes = input.readNBytes(65537);
            if (bytes.length > 65536) throw new IllegalArgumentException("Kafka CA exceeds 64 KiB");
            pem = StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString().trim();
        }
        if (!pem.matches("(?s)-----BEGIN CERTIFICATE-----\\s+[A-Za-z0-9+/=\\r\\n]+\\s*-----END CERTIFICATE-----"))
            throw new IllegalArgumentException("Supply one PEM CA certificate");
        var certificates = CertificateFactory.getInstance("X.509").generateCertificates(
                new ByteArrayInputStream(pem.getBytes(StandardCharsets.US_ASCII)));
        if (certificates.size() != 1 || !(certificates.iterator().next() instanceof X509Certificate ca)
                || ca.getBasicConstraints() < 0)
            throw new IllegalArgumentException("Supply one X.509 CA certificate");
        ca.checkValidity();
        String actual = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(ca.getEncoded()));
        if (!caSha256.equals(actual)) throw new IllegalArgumentException("Kafka CA fingerprint differs from configuration");
        String jaas = jaas(principal, password);
        return Map.of("security.protocol", protocol, "sasl.mechanism", mechanism, "sasl.jaas.config", jaas,
                "ssl.truststore.type", "PEM", "ssl.truststore.certificates", pem,
                "ssl.endpoint.identification.algorithm", "https");
    }

    static boolean validBootstrap(String address) {
        if (address == null || address.length() > 260) return false;
        int colon = address.lastIndexOf(':');
        if (colon < 1 || !address.substring(colon + 1).matches("[1-9][0-9]{0,4}")) return false;
        if (Integer.parseInt(address.substring(colon + 1)) > 65535) return false;
        String host = address.substring(0, colon);
        if (host.length() > 253) return false;
        for (String label : host.split("\\.", -1)) {
            if (!label.matches("[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")) return false;
        }
        return true;
    }

    private static boolean scalarCredential(String text) {
        for (int i = 0; i < text.length();) {
            int point = text.codePointAt(i);
            if (Character.isISOControl(point) || point >= 0xd800 && point <= 0xdfff) return false;
            i += Character.charCount(point);
        }
        return true;
    }
    static String jaas(String principal, String password) {
        return "org.apache.kafka.common.security.scram.ScramLoginModule required username="
                + quote(principal) + " password=" + quote(password) + ";";
    }
    private static String quote(String text) { return "\"" + text.replace("\\", "\\\\").replace("\"", "\\\"") + "\""; }
}
