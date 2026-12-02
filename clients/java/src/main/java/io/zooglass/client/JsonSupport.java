package io.zooglass.client;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import tools.jackson.core.JacksonException;
import tools.jackson.core.JsonParser;
import tools.jackson.core.JsonToken;
import tools.jackson.core.ObjectReadContext;
import tools.jackson.core.StreamReadConstraints;
import tools.jackson.core.StreamReadFeature;
import tools.jackson.core.json.JsonFactory;

/** Reads the standalone client's bounded JSON grammar while retaining protocol number spellings. */
final class JsonSupport {
    static final int MAX_BYTES = 16 * 1024 * 1024;
    static final long MAX_SEQUENCE = 9_007_199_254_740_991L;
    private static final int MAX_DEPTH = 64;
    private static final int MAX_DIGITS = 4096;
    private static final JsonFactory FACTORY = JsonFactory.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .streamReadConstraints(StreamReadConstraints.builder()
                    .maxNestingDepth(MAX_DEPTH + 1)
                    .maxNameLength(MAX_BYTES)
                    .maxStringLength(MAX_BYTES)
                    .maxNumberLength(MAX_BYTES)
                    .build())
            .build();

    record Document(Map<?, ?> root, int requiredBytes) {}
    private record NumberToken(String text) {}

    private final int limit;
    private final boolean skipPayload;
    private int canonicalBytes;

    private JsonSupport(int limit, boolean skipPayload) {
        this.limit = limit;
        this.skipPayload = skipPayload;
    }

    static void checkLimit(int limit) {
        if (limit < 1 || limit > MAX_BYTES) throw new IllegalArgumentException("Invalid JSON byte limit");
    }

    static Document read(String text, int limit, boolean skipPayload) {
        checkLimit(limit);
        if (text == null || text.length() > limit) throw new IllegalArgumentException("JSON byte limit exceeded");
        int bytes = stringBytes(text, false);
        if (bytes > limit) throw new IllegalArgumentException("JSON byte limit exceeded");
        var reader = new JsonSupport(limit, skipPayload);
        try (var parser = FACTORY.createParser(ObjectReadContext.empty(), text)) {
            var root = object(reader.value(parser, parser.nextToken(), 0, true));
            if (parser.nextToken() != null) throw new IllegalArgumentException("Unexpected trailing JSON");
            return new Document(root, Math.max(bytes, reader.canonicalBytes));
        } catch (JacksonException invalid) {
            throw new IllegalArgumentException("Invalid JSON");
        }
    }

    private Object value(JsonParser parser, JsonToken token, int depth, boolean retain) {
        if (depth > MAX_DEPTH || token == null) throw new IllegalArgumentException("Invalid JSON nesting or value");
        return switch (token) {
            case START_OBJECT -> {
                reserve(2);
                Map<String, Object> values = retain ? new HashMap<>() : Map.of();
                boolean first = true;
                while (parser.nextToken() == JsonToken.PROPERTY_NAME) {
                    String name = parser.currentName();
                    reserve(stringBytes(name, true) + (first ? 1 : 2));
                    first = false;
                    boolean keepValue = retain && !(skipPayload && depth == 0 && name.equals("payload"));
                    Object child = value(parser, parser.nextToken(), depth + 1, keepValue);
                    if (retain) values.put(name, child);
                }
                if (parser.currentToken() != JsonToken.END_OBJECT) throw new IllegalArgumentException("Invalid JSON object");
                yield values;
            }
            case START_ARRAY -> {
                reserve(2);
                List<Object> values = retain ? new ArrayList<>() : List.of();
                boolean first = true;
                JsonToken item;
                while ((item = parser.nextToken()) != JsonToken.END_ARRAY) {
                    if (!first) reserve(1);
                    first = false;
                    Object child = value(parser, item, depth + 1, retain);
                    if (retain) values.add(child);
                }
                yield values;
            }
            case VALUE_STRING -> {
                String string = parser.getString();
                reserve(stringBytes(string, true));
                yield string;
            }
            case VALUE_NUMBER_INT, VALUE_NUMBER_FLOAT -> {
                String number = parser.getString();
                reserve(decimalLength(number));
                yield retain ? new NumberToken(number) : null;
            }
            case VALUE_TRUE, VALUE_FALSE, VALUE_NULL -> {
                reserve(token.asString().length());
                yield switch (token) {
                    case VALUE_TRUE -> Boolean.TRUE;
                    case VALUE_FALSE -> Boolean.FALSE;
                    default -> null;
                };
            }
            default -> throw new IllegalArgumentException("Unexpected JSON token");
        };
    }

    private void reserve(int bytes) {
        canonicalBytes += bytes;
        if (canonicalBytes > limit) throw new IllegalArgumentException("Canonical JSON exceeds byte limit");
    }

    /** Count UTF-8 bytes, including JSON.stringify's short escapes when counting a quoted string. */
    private static int stringBytes(String value, boolean quoted) {
        int size = quoted ? 2 : 0;
        for (int i = 0; i < value.length();) {
            int point = value.codePointAt(i);
            i += Character.charCount(point);
            if (point >= 0xd800 && point <= 0xdfff) throw new IllegalArgumentException("Unpaired Unicode surrogate");
            if (quoted && (point < 32 || point == '"' || point == '\\')) {
                size += switch (point) {
                    case '"', '\\', '\b', '\t', '\n', '\f', '\r' -> 2;
                    default -> 6;
                };
            } else if (point < 0x80) size++;
            else if (point < 0x800) size += 2;
            else if (point < 0x10000) size += 3;
            else size += 4;
        }
        return size;
    }

    private static int decimalLength(String token) {
        int start = token.startsWith("-") ? 1 : 0;
        int end = token.indexOf('e');
        if (end < 0) end = token.indexOf('E');
        if (end < 0) end = token.length();
        int dot = token.indexOf('.');
        int whole = (dot < 0 ? end : dot) - start;
        int fraction = dot < 0 ? 0 : end - dot - 1;
        int digits = whole + fraction;
        if (digits > MAX_DIGITS) throw new IllegalArgumentException("Decimal digit limit exceeded");
        try {
            var decimal = new BigDecimal(token);
            long exponent = (long) fraction - decimal.scale();
            long point = whole + exponent;
            long expandedDigits = point <= 0 ? 1 - point + digits : Math.max(point, digits);
            if (Math.abs(exponent) > MAX_DIGITS || expandedDigits > MAX_DIGITS)
                throw new IllegalArgumentException("Expanded decimal limit exceeded");
            return decimal.stripTrailingZeros().toPlainString().length();
        } catch (NumberFormatException invalidExponent) {
            throw new IllegalArgumentException("Invalid decimal exponent");
        }
    }

    static Map<?, ?> object(Object value) {
        if (value instanceof Map<?, ?> result) return result;
        throw new IllegalArgumentException("Expected JSON object");
    }

    static List<?> array(Object value) {
        if (value instanceof List<?> result) return result;
        throw new IllegalArgumentException("Expected JSON array");
    }

    static void keys(Map<?, ?> value, Set<String> required, String... optional) {
        var keys = value.keySet();
        var allowedExtra = List.of(optional);
        if (!keys.containsAll(required)
                || keys.stream().anyMatch(key -> !required.contains(key) && !allowedExtra.contains(key)))
            throw new IllegalArgumentException("Unexpected JSON fields");
    }

    static String identifier(Object value) {
        if (value instanceof String id && !id.isBlank()) return id;
        throw new IllegalArgumentException("Expected nonblank identifier");
    }

    static long integer(Object value, long minimum, long maximum) {
        if (!(value instanceof NumberToken(String text)) || text.isEmpty() || text.charAt(0) == '-')
            throw new IllegalArgumentException("Expected unsigned integral JSON token");
        try {
            long number = Long.parseLong(text);
            if (number >= minimum && number <= maximum) return number;
        } catch (NumberFormatException invalid) {
            // Fractional, exponential, and out-of-range spellings cannot identify a publication.
        }
        throw new IllegalArgumentException("Invalid integral protocol number");
    }
}
