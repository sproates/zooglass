package io.zooglass.client;

import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.List;
import java.util.Objects;

/** Handwritten wire fixtures; this suite runs against explicitly prepared classes. */
public final class WireContractTest {
    private static final int LIMIT = 64 * 1024;
    private static final String EVENT = """
            {"sourceId":"feed","epoch":"run","sourceEntityId":"item","publicationSequence":1,
             "type":"reading","payload":{"amount":9007199254740993}}
            """;
    private static final PreparedPublication.Identity ID = new PreparedPublication.Identity("feed", "run", "item", 1);
    private static final String ACCEPTED = """
            {"viewId":"orders","entityId":"o1","status":"accepted","reason":null,"changedFields":[],
             "fields":[{"field":"total","status":"accepted","reason":null,"changed":false}]}
            """;
    private static final Receipt.RequiredTarget TOTAL = new Receipt.RequiredTarget("orders", "o1", "total");
    private static final Receipt.RequiredTarget MISSING = new Receipt.RequiredTarget("orders", "o1", "missing");

    public static void main(String[] args) {
        originalPublication();
        jsonAdmission();
        numericBudgets();
        admissionAndCorrelation();
        requiredTargets();
        legacyDuplicates();
        malformedReceipts();
        System.out.println("Publication wire contract passed");
    }

    private static void originalPublication() {
        String raw = " \t" + EVENT.replace("\"publicationSequence\":1", "\"publication\\u0053equence\":9007199254740991")
                .replace("\"amount\"", "\"publicationSequence\":1.0,\"amount\"");
        byte[] original = raw.getBytes(StandardCharsets.UTF_8);
        var prepared = PreparedPublication.prepare(original, LIMIT);
        Arrays.fill(original, (byte) 0);
        Arrays.fill(prepared.bytes(), (byte) 0);
        equal(raw, prepared.text());
        equal(raw, new String(prepared.bytes(), StandardCharsets.UTF_8));
        equal(new PreparedPublication.Identity("feed", "run", "item", 9_007_199_254_740_991L), prepared.identity());
        equal(ID, PreparedPublication.prepare(EVENT).identity());
        for (String sequence : List.of("0", "-0", "-1", "1.0", "1e0", "\"1\"", "9007199254740992"))
            invalid(() -> PreparedPublication.prepare(EVENT.replace("\"publicationSequence\":1", "\"publicationSequence\":" + sequence)));
    }

    private static void jsonAdmission() {
        for (String json : List.of("\ufeff" + EVENT, EVENT + "{}", EVENT.replace("\"item\"", "\"\\ud800\""),
                EVENT.replace("\"item\"", "\"" + (char) 0xdcff + "\""), EVENT.replace("\"item\"", "\"\\u001c\""),
                EVENT.replace("\"epoch\":", "\"ep\\u006fch\":null,\"epoch\":"),
                EVENT.replace("\"amount\":", "\"a\\u006dount\":null,\"amount\":"),
                EVENT.replace("\"type\":", "\"fact\":{},\"type\":"),
                EVENT.replace("{\"amount\":9007199254740993}", "[9007199254740993]"),
                EVENT.replace("{\"amount\":9007199254740993}", "null"),
                EVENT.replace("9007199254740993", "[".repeat(65) + "0" + "]".repeat(65))))
            invalid(() -> PreparedPublication.prepare(json));
        equal("\u00a0", PreparedPublication.prepare(EVENT.replace("\"item\"", "\"\\u00a0\"")).identity().sourceEntityId());
        byte[] invalidUtf8 = EVENT.getBytes(StandardCharsets.UTF_8);
        invalidUtf8[3] = (byte) 0xff;
        invalid(() -> PreparedPublication.prepare(invalidUtf8, LIMIT));
        invalid(() -> PreparedPublication.prepare(EVENT, 0));
        invalid(() -> PreparedPublication.prepare(EVENT, JsonSupport.MAX_BYTES + 1));
    }

    private static void numericBudgets() {
        String compact = EVENT.replace("\n", "").replace(" ", "");
        String expanded = compact.replace("9007199254740993", "1e100");
        int canonical = compact.replace("9007199254740993", "1" + "0".repeat(100)).length();
        var prepared = PreparedPublication.prepare(expanded, canonical);
        invalid(() -> prepared.requireByteLimit(canonical - 1));
        invalid(() -> PreparedPublication.prepare(expanded.getBytes(StandardCharsets.UTF_8), canonical - 1));
        var padded = PreparedPublication.prepare(" ".repeat(200) + compact);
        invalid(() -> padded.requireByteLimit(compact.length() + 199));
        for (String number : List.of("1e4096", "0e-4096", "1e2147483647", "1".repeat(4097)))
            invalid(() -> PreparedPublication.prepare(compact.replace("9007199254740993", number)));
        for (String number : List.of("1e4095", "-1e-4095", "0." + "0".repeat(4094) + "1", "-0.00e0"))
            PreparedPublication.prepare(compact.replace("9007199254740993", number));
    }

    private static String receipt(String status, String reason, String version, String targets) {
        return """
                {"status":"%s","reason":"%s","stream":{"sourceId":"feed","epoch":"run","sourceEntityId":"item"},
                 "publicationSequence":1,"version":%s,"changedViews":[]%s}
                """.formatted(status, reason, version, targets == null ? "" : ",\"targets\":" + targets);
    }

    private static Receipt parse(String text) {
        return Receipt.parse(text, ID, LIMIT);
    }

    private static void admissionAndCorrelation() {
        String raw = receipt("committed", "sqlite", "9223372036854775807", "[" + ACCEPTED + "]");
        var durable = parse(raw);
        equal(raw, durable.raw());
        equal("9223372036854775807", durable.version());
        equal(ID, durable.identity());
        equal(true, durable.durable());
        equal("passed", durable.assess(List.of(TOTAL)).status());
        equal(false, parse(receipt("applied", "memory", "1", "[" + ACCEPTED + "]")).durable());
        equal(false, parse(receipt("duplicate", "alreadyApplied", "1", "[" + ACCEPTED + "]")).durable());
        equal(true, parse(receipt("duplicate", "alreadyCommitted", "1", "[" + ACCEPTED + "]")).durable());
        equal("0", parse(receipt("rejected", "identityConflict", "0", "[]")).version());
        equal(null, parse(receipt("failed", "processingFailure", "null", "[]")).version());
        for (String part : List.of("\"feed\"", "\"run\"", "\"item\""))
            invalid(() -> parse(raw.replace(part, "\"other\"")));
        invalid(() -> parse(raw.replace("\"publicationSequence\":1", "\"publicationSequence\":2")));
        invalid(() -> Receipt.parse(raw, ID, 10));
    }

    private static void requiredTargets() {
        String mixed = """
                [{"viewId":"orders","entityId":"o1","status":"accepted","reason":null,
                  "changedFields":["total","late","earlier"],"fields":[
                    {"field":"total","status":"accepted","reason":null,"changed":true},
                    {"field":"late","status":"rejected","reason":"behindWatermark","changed":true}]}]
                """;
        var evidence = parse(receipt("committed", "sqlite", "1", mixed));
        equal(true, evidence.durable());
        var late = new Receipt.RequiredTarget("orders", "o1", "late");
        var assessment = evidence.assess(List.of(MISSING, TOTAL, late));
        equal("failed", assessment.status());
        equal(List.of("unknown", "passed", "failed"),
                assessment.outcomes().stream().map(Receipt.RequiredOutcome::status).toList());
        equal("behindWatermark", assessment.outcomes().get(2).reason());
        equal("unknown", evidence.assess(List.of(new Receipt.RequiredTarget("orders", "other", "total"))).status());
        invalid(() -> evidence.assess(List.of()));
        String unmapped = """
                [{"viewId":"orders","entityId":null,"status":"rejected","reason":"unknownEntityMapping",
                  "changedFields":[],"fields":[]}]
                """;
        equal("failed", parse(receipt("committed", "sqlite", "1", unmapped)).assess(List.of(TOTAL)).status());
        invalid(() -> new Receipt.RequiredTarget(" ", "o1", "total"));
    }

    private static void legacyDuplicates() {
        for (String targets : Arrays.asList(null, "null", "[" + ACCEPTED.replaceAll(",\\s*\"fields\":\\[.*?}]", "") + "]",
                "[" + ACCEPTED.replaceAll("\"fields\":\\[.*?}]", "\"fields\":null") + "]")) {
            var old = parse(receipt("duplicate", "alreadyCommitted", "2", targets));
            equal(true, old.durable());
            equal("unknown", old.assess(List.of(TOTAL)).status());
            invalid(() -> parse(receipt("committed", "sqlite", "2", targets)));
        }
    }

    private static void malformedReceipts() {
        for (String version : List.of("-0", "\"0\"", "0.0", "0e0", "9223372036854775808", "null"))
            invalid(() -> parse(receipt("rejected", "unknownSource", version, "[]")));
        for (String raw : List.of(receipt("failed", "processingFailure", "1", "[]"),
                receipt("committed", "memory", "1", "[]"), receipt("applied", "memory", "0", "[]"),
                receipt("rejected", "future", "1", "[]"), receipt("failed", "processingFailure", "null", "[" + ACCEPTED + "]"),
                receipt("committed", "sqlite", "1", "[" + ACCEPTED + "," + ACCEPTED + "]"),
                receipt("duplicate", "alreadyCommitted", "1", "null").replace("\"changedViews\":[]", "\"changedViews\":[\"orders\"]"),
                receipt("committed", "sqlite", "1", "[" + ACCEPTED.replace("false", "true") + "]"),
                receipt("committed", "sqlite", "1", "[" + ACCEPTED.replace("\"accepted\"", "\"newStatus\"") + "]"),
                receipt("committed", "sqlite", "1", "[]").replace("\"version\":", "\"ver\\u0073ion\":1,\"version\":")))
            invalid(() -> parse(raw));
    }

    private static void equal(Object expected, Object actual) {
        if (!Objects.equals(expected, actual)) throw new AssertionError("Expected " + expected + ", got " + actual);
    }

    private static void invalid(Runnable operation) {
        try { operation.run(); }
        catch (IllegalArgumentException expected) { return; }
        throw new AssertionError("Expected wire refusal");
    }
}
