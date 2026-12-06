package io.zooglass.embedded;

/** Sanitised configuration diagnostic; no raw parser cause or input document is retained. */
public final class EmbeddedConfigurationException extends IllegalArgumentException {
    private final String code;
    private final String path;
    private final String reason;

    public EmbeddedConfigurationException(String code, String path, String reason) {
        super(code + " at " + (path.isEmpty() ? "/" : path) + ": " + reason);
        this.code = code;
        this.path = path;
        this.reason = reason;
    }

    public String code() { return code; }
    public String path() { return path; }
    public String reason() { return reason; }
}
