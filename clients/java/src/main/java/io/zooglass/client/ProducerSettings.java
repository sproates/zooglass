package io.zooglass.client;

import java.net.URI;

/** The first profile is a protected, direct loopback operator connection. */
public final class ProducerSettings {
    final URI endpoint;
    final String bearer;
    final int maxPublicationBytes;
    final int maxReceiptBytes;
    final int maxAttempts;
    final int stepTimeoutMs;
    final int episodeTimeoutMs;

    public ProducerSettings(String origin, String bearer) {
        this(origin, bearer, 64 * 1024, 1024 * 1024, 3, 5000, 30000);
    }

    public ProducerSettings(String origin, String bearer, int maxPublicationBytes,
                            int maxReceiptBytes, int maxAttempts,
                            int stepTimeoutMs, int episodeTimeoutMs) {
        if (origin == null || !origin.matches("http://127\\.0\\.0\\.1:[1-9][0-9]{0,4}")
                || URI.create(origin).getPort() > 65535) {
            throw new IllegalArgumentException("Configure http://127.0.0.1 with an explicit port and no path");
        }
        if (bearer == null || bearer.length() < 32 || bearer.length() > 4096
                || !bearer.matches("[A-Za-z0-9._~+/-]+=*")) {
            throw new IllegalArgumentException("Configure a bounded bearer credential without whitespace");
        }
        this.endpoint = URI.create(origin.replaceFirst("http:", "ws:") + "/events");
        this.bearer = bearer;
        this.maxPublicationBytes = bounded(maxPublicationBytes, 16 * 1024 * 1024);
        this.maxReceiptBytes = bounded(maxReceiptBytes, 16 * 1024 * 1024);
        this.maxAttempts = bounded(maxAttempts, 3);
        this.stepTimeoutMs = bounded(stepTimeoutMs, 5000);
        this.episodeTimeoutMs = bounded(episodeTimeoutMs, 30000);
    }

    private static int bounded(int value, int maximum) {
        if (value < 1 || value > maximum) throw new IllegalArgumentException("Invalid client bound");
        return value;
    }
}
