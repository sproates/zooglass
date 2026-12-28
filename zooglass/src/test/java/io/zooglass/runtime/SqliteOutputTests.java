package io.zooglass.runtime;

import static io.zooglass.runtime.StateRowJson.JSON;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import io.zooglass.api.ViewSnapshot;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class SqliteOutputTests {
    @TempDir Path directory;

    static RuntimeConfiguration configuration(boolean required) {
        var sources = List.of("order", "payment", "stock");
        var fields = new java.util.TreeMap<String, RuntimeConfiguration.Field>();
        sources.forEach(id -> fields.put(id, new RuntimeConfiguration.Field(id, "updated", "latestBySequence")));
        var gate = required ? new RuntimeConfiguration.Exposure("requireContributions", sources, 10L) : null;
        return new RuntimeConfiguration(2, "sqlite", 30, 10, 10,
                sources.stream().map(id -> new RuntimeConfiguration.Source(id, "v1")).toList(),
                List.of(new RuntimeConfiguration.View("dispatch", fields, null, gate)));
    }

    static Publication event(String source, long sequence, String value) {
        return new Publication(source, "v1", "order-42", sequence, "updated",
                JSON.createObjectNode().put("value", value));
    }

    static List<OutputRecord> records(Path file) throws Exception {
        var result = new ArrayList<OutputRecord>();
        try (var db = SqliteConnection.openExisting(file.toString());
                var query = db.createStatement();
                var rows = query.executeQuery("SELECT envelope FROM output_records ORDER BY position")) {
            while (rows.next()) result.add(OutputRecord.decode(rows.getBytes(1)));
        }
        return result;
    }

    @Test
    void recoveryUsesTheSamePropertyNameLimitAsPublicationParsing() {
        var file = directory.resolve("orders");
        var config = configuration(false);
        String key = "界".repeat(20_000);
        var input = IdentityFixtures.parse("order", "v1", "A", 1, "updated", "{\"" + key + "\":42}");
        OutputProfile profile;
        try (var owner = OutputProfile.create(file, config, "worker", 1, 131072, 131072)) {
            profile = owner.outputProfile;
            assertThat(owner.apply(input).status()).isEqualTo("committed");
        }
        try (var owner = profile.reopen(file, config)) {
            var snapshot = owner.projectedSnapshot("dispatch", "A").orElseThrow();
            assertThat(snapshot.data().get("order").get(key).intValue()).isEqualTo(42);
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"reserved", "unavailable"})
    void retainsEachPublicRevisionIncludingTheMissedTransition(String fourth) throws Exception {
        var file = directory.resolve("orders");
        var config = configuration(true);
        var expected = new ArrayList<ViewSnapshot>();
        var last = event("stock", 3, "held");
        OutputProfile profile;
        try (var owner = OutputProfile.create(file, config, "fulfilment", 5, 50000, 10000)) {
            profile = owner.outputProfile;
            for (var input : List.of(event("order", 1, "open"), event("payment", 1, "paid"),
                    event("stock", 1, "held"), event("stock", 2, fourth), last)) {
                assertThat(owner.apply(input).status()).isEqualTo("committed");
                expected.add(owner.projectedSnapshot("dispatch", "order-42").orElseThrow());
            }
            assertThat(owner.apply(last).status()).isEqualTo("duplicate");
        }
        try (var owner = profile.reopen(file, config)) {
            assertThat(owner.apply(last).reason()).isEqualTo("alreadyCommitted");
        }
        var output = records(file);
        assertThat(output).extracting(OutputRecord::offset).containsExactly(1L, 2L, 3L, 4L, 5L);
        assertThat(output).extracting(OutputRecord::snapshot).containsExactlyElementsOf(expected);
        assertThat(output).allSatisfy(record -> {
            assertThat(record.feedId()).isEqualTo(profile.feedId());
            assertThat(record.consumer()).isEqualTo("fulfilment");
        });
        for (var record : output.subList(0, 2)) {
            assertThat(record.snapshot().status().publication()).isEqualTo("waiting");
            assertThat(record.snapshot().data()).isEmpty();
            assertThat(record.snapshot().provenance()).isEmpty();
            assertThat(record.snapshot().publicationSequences()).isEmpty();
        }
        assertThat(output.subList(2, 5)).extracting(r -> r.snapshot().data().get("stock").get("value").asText())
                .containsExactly("held", fourth, "held");
    }

    @Test
    void publicVersionDrivesOutputAcrossEntitiesAndStatusOnlyChanges() throws Exception {
        var file = directory.resolve("orders");
        var config = configuration(false);
        var number = JSON.readTree("{\"amount\":12345678901234567890.123456789}");
        try (var owner = OutputProfile.create(file, config, "worker", 4, 40000, 10000)) {
            for (int i = 1; i <= 2; i++) {
                owner.apply(new Publication("order", "v1", "A", i, "other", number));
            }
            owner.apply(event("order", 1, "open"));
            owner.apply(new Publication("order", "v1", "A", 3, "updated", number));
            owner.apply(new Publication("order", "v1", "A", 4, "updated", number));
            assertThat(owner.apply(event("order", 1, "different")).reason()).isEqualTo("identityConflict");
            assertThat(owner.applyExplained(event("order", 2, "closed")).outcome().reason()).isEqualTo("outputFull");
            assertThat(owner.apply(event("order", 1, "open")).status()).isEqualTo("duplicate");
            assertThat(owner.apply(new Publication("order", "v1", "A", 5, "other", number)).status())
                    .isEqualTo("committed");
        }
        var output = records(file);
        assertThat(output).extracting(OutputRecord::offset).containsExactly(1L, 2L, 3L, 4L);
        assertThat(output).extracting(r -> r.snapshot().version()).containsExactly(1L, 3L, 4L, 5L);
        assertThat(output).extracting(r -> r.snapshot().entityId()).containsExactly("A", "order-42", "A", "A");
        assertThat(output.getFirst().snapshot().data()).isEmpty();
        assertThat(output.getLast().snapshot().data().get("order")).isEqualTo(number);
        assertThat(output.getLast().snapshot().publicationSequences().get("order")).containsExactly(4L);
    }

    @Test
    void oversizedReleaseLeavesWaitingStateAndIdentityAvailableForCorrection() throws Exception {
        var file = directory.resolve("orders");
        var config = configuration(true);
        var stock = event("stock", 1, "held");
        OutputProfile profile;
        try (var owner = OutputProfile.create(file, config, "worker", 10, 50000, 4096)) {
            profile = owner.outputProfile;
            owner.apply(event("order", 1, "x".repeat(10000)));
            owner.apply(event("payment", 1, "paid"));
            assertThat(owner.apply(stock).reason()).isEqualTo("outputRecordTooLarge");
            assertThat(owner.projectedSnapshot("dispatch", "order-42").orElseThrow().version()).isEqualTo(2);
        }
        try (var owner = profile.reopen(file, config)) {
            owner.apply(event("order", 2, "open"));
            assertThat(owner.apply(stock).status()).isEqualTo("committed");
        }
        assertThat(records(file).getLast().snapshot().status().publication()).isEqualTo("ready");
    }

    @Test
    void exactEnvelopeBudgetAllowsOneChangeAndRefusalDoesNotNotifyOrAdvanceFloor() throws Exception {
        var config = configuration(false);
        var input = event("order", 1, "open");
        var probe = directory.resolve("probe");
        try (var owner = OutputProfile.create(probe, config, "worker", 10, 50000, 10000)) {
            owner.apply(input);
        }
        int size = records(probe).getFirst().encode(10000).length;
        var file = directory.resolve("orders");
        var notifications = new ArrayList<Long>();
        try (var owner = OutputProfile.create(file, config, "worker", 10, size, size)) {
            owner.listen(view -> notifications.add(view.version()));
            assertThat(owner.apply(input).status()).isEqualTo("committed");
            assertThat(owner.apply(event("order", 2, "open")).reason()).isEqualTo("outputFull");
            assertThat(owner.apply(event("order", 99, "open")).status()).isEqualTo("rejected");
            assertThat(owner.apply(input).status()).isEqualTo("duplicate");
            assertThat(notifications).containsExactly(1L);
        }
        assertThat(records(file)).hasSize(1);
    }
}
