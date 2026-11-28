package io.zooglass.runtime;

import com.fasterxml.jackson.annotation.JsonInclude;

import io.zooglass.delivery.DisconnectOnOverflow;
import io.zooglass.delivery.FreshSnapshot;
import io.zooglass.delivery.SlowClientPolicy;
import io.zooglass.strategy.fact.FactRevisionSelection;
import io.zooglass.strategy.freshness.FreshnessStrategy;
import io.zooglass.strategy.freshness.FreshnessStrategySelection;
import io.zooglass.strategy.publication.PublicationStrategy;
import io.zooglass.strategy.publication.PublicationStrategySelection;

import org.springframework.core.io.ResourceLoader;

import tools.jackson.core.StreamReadFeature;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.MapperFeature;
import tools.jackson.databind.cfg.CoercionAction;
import tools.jackson.databind.cfg.CoercionInputShape;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.type.LogicalType;

import java.io.IOException;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

/** Startup definitions bind storage, source inputs and view-local strategies. */
public record RuntimeConfiguration(
        int contractVersion,
        String storage,
        int maxStreams,
        int identityWindow,
        int maxHistoryEntries,
        List<Source> sources,
        List<View> views,
        Delivery delivery) {

    public RuntimeConfiguration(
            int contractVersion,
            String storage,
            int maxStreams,
            int identityWindow,
            int maxHistoryEntries,
            List<Source> sources,
            List<View> views) {
        this(
                contractVersion,
                storage,
                maxStreams,
                identityWindow,
                maxHistoryEntries,
                sources,
                views,
                null);
    }

    public record Delivery(
            FreshSnapshot recovery,
            SlowClientPolicy slowClient,
            Integer maxQueuedMessages,
            Long maxQueuedBytes,
            @JsonInclude(value = JsonInclude.Include.CUSTOM, valueFilter = InlineOutput.class)
            OutputExecution execution) {
        public Delivery(FreshSnapshot recovery, SlowClientPolicy slowClient,
                Integer maxQueuedMessages, Long maxQueuedBytes) {
            this(recovery, slowClient, maxQueuedMessages, maxQueuedBytes, null);
        }

        public Delivery(FreshSnapshot recovery) {
            this(recovery, null, null, null);
        }

        public Delivery {
            execution = execution == null ? OutputExecution.inline() : execution;
            recovery = recovery == null ? FreshSnapshot.INSTANCE : recovery;
            slowClient = slowClient == null ? DisconnectOnOverflow.INSTANCE : slowClient;
            maxQueuedMessages = maxQueuedMessages == null ? 128 : maxQueuedMessages;
            maxQueuedBytes = maxQueuedBytes == null ? 1_048_576L : maxQueuedBytes;
            if (maxQueuedMessages < 2 || maxQueuedBytes <= 0) {
                throw new IllegalArgumentException(
                        "Delivery requires at least two message slots and a positive byte budget");
            }
            execution.validateReadyBudget(maxQueuedMessages, maxQueuedBytes);
        }
    }

    /** Preserve existing persisted/HA configuration identities for the unchanged inline default. */
    public static final class InlineOutput {
        @Override public boolean equals(Object value) {
            return value instanceof OutputExecution execution && !execution.parallelOutput();
        }
        @Override public int hashCode() { return 0; }
    }

    public record OutputExecution(
            String mode, int workers, int maxSessions, int pendingMessagesPerSession,
            int maxSnapshotNodes, int maxSnapshotUtf16Units, int maxPreparedBytes) {
        @com.fasterxml.jackson.annotation.JsonCreator
        public static OutputExecution decode(
                @com.fasterxml.jackson.annotation.JsonProperty("mode") String mode,
                @com.fasterxml.jackson.annotation.JsonProperty("workers") Integer workers,
                @com.fasterxml.jackson.annotation.JsonProperty("maxSessions") Integer maxSessions,
                @com.fasterxml.jackson.annotation.JsonProperty("pendingMessagesPerSession") Integer pendingMessagesPerSession,
                @com.fasterxml.jackson.annotation.JsonProperty("maxSnapshotNodes") Integer maxSnapshotNodes,
                @com.fasterxml.jackson.annotation.JsonProperty("maxSnapshotUtf16Units") Integer maxSnapshotUtf16Units,
                @com.fasterxml.jackson.annotation.JsonProperty("maxPreparedBytes") Integer maxPreparedBytes) {
            if ("inline".equals(mode)) {
                if (workers != null || maxSessions != null || pendingMessagesPerSession != null
                        || maxSnapshotNodes != null || maxSnapshotUtf16Units != null || maxPreparedBytes != null)
                    throw new IllegalArgumentException("Inline output accepts only mode");
                return inline();
            }
            if (workers == null || maxSessions == null || pendingMessagesPerSession == null
                    || maxSnapshotNodes == null || maxSnapshotUtf16Units == null || maxPreparedBytes == null)
                throw new IllegalArgumentException("Parallel output requires all explicit limits");
            return new OutputExecution(mode, workers, maxSessions, pendingMessagesPerSession,
                    maxSnapshotNodes, maxSnapshotUtf16Units, maxPreparedBytes);
        }

        public static OutputExecution inline() {
            return new OutputExecution("inline", 0, 0, 0, 0, 0, 0);
        }

        public OutputExecution {
            if ("inline".equals(mode)) {
                if (workers != 0 || maxSessions != 0 || pendingMessagesPerSession != 0
                        || maxSnapshotNodes != 0 || maxSnapshotUtf16Units != 0 || maxPreparedBytes != 0)
                    throw new IllegalArgumentException("Inline output accepts no preparation limits");
            } else if ("parallelOutput".equals(mode)) {
                range("workers", workers, 1, 32);
                range("maxSessions", maxSessions, 1, 256);
                range("pendingMessagesPerSession", pendingMessagesPerSession, 2, 128);
                range("maxSnapshotNodes", maxSnapshotNodes, 1, 1_000_000);
                range("maxSnapshotUtf16Units", maxSnapshotUtf16Units, 1, 16_777_216);
                range("maxPreparedBytes", maxPreparedBytes, 1, 16_777_216);
                long slots = Math.multiplyExact((long) maxSessions, pendingMessagesPerSession);
                product("prepared bytes", slots, maxPreparedBytes, 256L * 1024 * 1024);
                product("snapshot nodes", slots, maxSnapshotNodes, 4_194_304);
                product("snapshot UTF-16 units", slots, maxSnapshotUtf16Units, 33_554_432);
            } else {
                throw new IllegalArgumentException("Unsupported output execution mode");
            }
        }

        public boolean parallelOutput() { return "parallelOutput".equals(mode); }

        private void validateReadyBudget(int messages, long bytes) {
            if (!parallelOutput()) return;
            if (bytes > 16L * 1024 * 1024)
                throw new IllegalArgumentException("Parallel output ready bytes exceed per-session limit");
            product("ready bytes", maxSessions, bytes, 256L * 1024 * 1024);
            product("ready messages", maxSessions, messages, 32_768);
        }

        private static void range(String name, int value, int minimum, int maximum) {
            if (value < minimum || value > maximum)
                throw new IllegalArgumentException(name + " outside parallel output limits");
        }

        private static void product(String name, long count, long value, long limit) {
            if (Math.multiplyExact(count, value) > limit)
                throw new IllegalArgumentException("Aggregate parallel output " + name + " exceed limit");
        }
    }

    public RuntimeConfiguration {
        delivery = delivery == null ? new Delivery(null) : delivery;
        sources = sources == null ? null : List.copyOf(sources);
        views = views == null ? null : List.copyOf(views);
    }

    public record Progress(
            String mode, Long startSequence, Long maxReceivedRanges, Long maxMissingRanges) {}

    public record Freshness(
            String mode, @JsonInclude(JsonInclude.Include.NON_NULL) Long staleAfterMillis) {
        FreshnessStrategy bind() {
            return FreshnessStrategySelection.select(mode, staleAfterMillis);
        }
    }

    public record Facts(String revision, Long maxRetainedFacts, Long minimumBirthSequence) {
        void validate() {
            FactRevisionSelection.select(revision);
            if (maxRetainedFacts == null
                    || minimumBirthSequence == null
                    || !FactEnvelope.validNumber(maxRetainedFacts)
                    || !FactEnvelope.validNumber(minimumBirthSequence)) {
                throw new IllegalArgumentException("Invalid fact bounds");
            }
        }
    }

    boolean tracksFacts() {
        return views.stream()
                .flatMap(view -> view.fields().values().stream())
                .anyMatch(field -> field.facts() != null);
    }

    boolean tracksAge() {
        return views.stream()
                .flatMap(view -> view.fields().values().stream())
                .anyMatch(field -> "receiptAge".equals(field.freshness().mode()));
    }

    public record Late(String mode) {}

    public record Source(String id, String epoch, Progress progress) {
        public Source(String id, String epoch) {
            this(id, epoch, null);
        }

        public Source {
            progress = progress == null ? new Progress("untracked", null, null, null) : progress;
        }
    }

    public record Entity(String mode, Map<String, String> keys) {
        public Entity {
            keys = keys == null ? null : Map.copyOf(keys);
        }
    }

    public record Exposure(String mode, List<String> fields, Long maxPendingEntities) {
        public Exposure {
            fields = fields == null ? null : fields.stream().sorted().toList();
        }

        PublicationStrategy bind(Set<String> declaredFields) {
            return PublicationStrategySelection.select(
                    mode, fields, maxPendingEntities, declaredFields);
        }
    }

    public record View(
            String id,
            Map<String, Field> fields,
            Map<String, Entity> entities,
            Exposure publication) {
        public View(String id, Map<String, Field> fields, Map<String, Entity> entities) {
            this(id, fields, entities, null);
        }

        public View(String id, Map<String, Field> fields) {
            this(id, fields, null);
        }

        public View {
            publication =
                    publication == null ? new Exposure("publishPartial", null, null) : publication;
            if (fields != null) {
                fields = Collections.unmodifiableMap(new TreeMap<>(fields));
            }
            var settings = new TreeMap<String, Entity>();
            if (entities != null) {
                settings.putAll(Map.copyOf(entities));
            }
            if (fields != null) {
                for (Field field : fields.values()) {
                    if (field != null) {
                        field.allInputs()
                                .forEach(
                                        input ->
                                                settings.putIfAbsent(
                                                        input.sourceId(),
                                                        new Entity("envelopeEntity", null)));
                    }
                }
            }
            entities = Map.copyOf(settings);
        }
    }

    public record Input(String sourceId, String type) {}

    public record Conflict(String mode, List<String> sources) {
        public Conflict {
            sources = sources == null ? null : List.copyOf(sources);
        }
    }

    /**
     * Single inputs normalise to shorthand; multi-input order is canonical, priority order is
     * retained.
     */
    public record Field(
            String sourceId,
            String type,
            String mode,
            List<Input> inputs,
            Conflict conflict,
            Late late,
            Freshness freshness,
            @JsonInclude(JsonInclude.Include.NON_NULL) Facts facts,
            @JsonInclude(JsonInclude.Include.NON_NULL) String property) {
        public Field(
                String sourceId,
                String type,
                String mode,
                List<Input> inputs,
                Conflict conflict,
                Late late,
                Freshness freshness,
                Facts facts) {
            this(sourceId, type, mode, inputs, conflict, late, freshness, facts, null);
        }

        public Field(
                String sourceId,
                String type,
                String mode,
                List<Input> inputs,
                Conflict conflict,
                Late late,
                Freshness freshness) {
            this(sourceId, type, mode, inputs, conflict, late, freshness, null);
        }

        public Field(
                String sourceId,
                String type,
                String mode,
                List<Input> inputs,
                Conflict conflict,
                Late late) {
            this(sourceId, type, mode, inputs, conflict, late, null);
        }

        public Field(
                String sourceId, String type, String mode, List<Input> inputs, Conflict conflict) {
            this(sourceId, type, mode, inputs, conflict, null);
        }

        public Field(String sourceId, String type, String mode) {
            this(sourceId, type, mode, null, null);
        }

        public Field {
            freshness = freshness == null ? new Freshness("unspecified", null) : freshness;
            late = late == null ? new Late("acceptLate") : late;
            if (inputs != null) {
                if (sourceId != null || type != null || inputs.isEmpty()) {
                    throw new IllegalArgumentException("Use either shorthand or nonempty inputs");
                }
                inputs =
                        inputs.stream()
                                .sorted(
                                        Comparator.comparing(Input::sourceId)
                                                .thenComparing(Input::type))
                                .toList();
                if (inputs.size() == 1) {
                    sourceId = inputs.getFirst().sourceId();
                    type = inputs.getFirst().type();
                    inputs = null;
                }
            }
            if (conflict != null && "independentFields".equals(conflict.mode())) {
                if (conflict.sources() != null) {
                    throw new IllegalArgumentException(
                            "Independent fields do not accept source ranks");
                }
                conflict = null;
            }
        }

        public List<Input> allInputs() {
            return inputs == null ? List.of(new Input(sourceId, type)) : inputs;
        }
    }

    static JsonMapper configurationMapper() {
        return JsonMapper.builder()
                .withCoercionConfig(
                        LogicalType.Textual,
                        coercion -> {
                            for (var shape :
                                    List.of(
                                            CoercionInputShape.Integer,
                                            CoercionInputShape.Float,
                                            CoercionInputShape.Boolean)) {
                                coercion.setCoercion(shape, CoercionAction.Fail);
                            }
                        })
                .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
                .disable(MapperFeature.ALLOW_COERCION_OF_SCALARS)
                .disable(DeserializationFeature.ACCEPT_FLOAT_AS_INT)
                .enable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES)
                .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
                .build();
    }

    static RuntimeConfiguration load(ResourceLoader resources, String location) {
        var mapper = configurationMapper();
        try (var input = resources.getResource(location).getInputStream()) {
            RuntimeConfiguration config = decode(mapper, mapper.readTree(input));
            if (config == null) {
                throw new IllegalArgumentException("Missing configuration");
            }
            config.validate();
            return config;
        } catch (IOException exception) {
            throw new IllegalStateException("Cannot load configuration: " + location, exception);
        }
    }

    static RuntimeConfiguration decode(JsonMapper mapper, JsonNode document) {
        return decode(mapper, document, ignored -> {});
    }

    static RuntimeConfiguration decode(
            JsonMapper mapper, JsonNode document, java.util.function.Consumer<String> context) {
        StoredJson.validateStrings(document);
        context.accept("/delivery");
        var delivery = document.path("delivery");
        if (document.has("delivery") && !delivery.isObject()) {
            throw new IllegalArgumentException("delivery must be an object");
        }
        if (delivery.has("recovery")
                && !FreshSnapshot.MODE.equals(delivery.path("recovery").asText())) {
            throw new IllegalArgumentException("Unsupported delivery recovery strategy");
        }
        if (delivery.has("slowClient") && !delivery.path("slowClient").isTextual()) {
            throw new IllegalArgumentException("slowClient must be a strategy name");
        }
        for (String limit : List.of("maxQueuedMessages", "maxQueuedBytes")) {
            if (delivery.has(limit) && !delivery.path(limit).isIntegralNumber()) {
                throw new IllegalArgumentException(limit + " must be an integer");
            }
        }
        if (delivery.has("execution")) {
            context.accept("/delivery/execution");
            var execution = delivery.path("execution");
            if (!execution.isObject() || !execution.path("mode").isTextual())
                throw new IllegalArgumentException("execution requires a mode object");
            for (String key : execution.propertyNames()) {
                if (key.equals("mode")) continue;
                if ("inline".equals(execution.path("mode").asText()))
                    throw new IllegalArgumentException("Inline output accepts only mode");
                if (!execution.path(key).isIntegralNumber())
                    throw new IllegalArgumentException("Output execution limits must be integers");
            }
        }
        var views = document.path("views");
        var viewNames = views.propertyNames().iterator();
        int viewIndex = 0;
        for (var view : views) {
            String name = views.isObject() ? viewNames.next() : Integer.toString(viewIndex++);
            validateViewDocument(view, context, "/views/" + ConfigurationInspection.pointerToken(name));
        }
        context.accept("");
        return mapper.treeToValue(document, RuntimeConfiguration.class);
    }

    static RuntimeConfiguration parseConfiguration(String json) {
        var mapper = configurationMapper();
        var config = decode(mapper, mapper.readTree(json));
        config.validate();
        return config;
    }

    static View parseView(String json) {
        var mapper = configurationMapper();
        var document = mapper.readTree(json);
        StoredJson.validateStrings(document);
        validateViewDocument(document);
        return mapper.treeToValue(document, View.class);
    }

    private static void validateViewDocument(JsonNode view) {
        validateViewDocument(view, ignored -> {}, "");
    }

    private static void validateViewDocument(
            JsonNode view, java.util.function.Consumer<String> context, String path) {
        context.accept(path);
        if (view == null || !view.isObject()) {
            throw new IllegalArgumentException("View must be an object");
        }
        var fields = view.path("fields");
        var names = fields.propertyNames().iterator();
        int fieldIndex = 0;
        for (var field : fields) {
            String name = fields.isObject() ? names.next() : Integer.toString(fieldIndex++);
            context.accept(path + "/fields/" + ConfigurationInspection.pointerToken(name));
            if (field.has("property") && !field.path("property").isTextual()) {
                throw new IllegalArgumentException("property must be a name");
            }
            if (field.has("facts") && !field.path("facts").isObject()) {
                throw new IllegalArgumentException("facts must be an object");
            }
            var freshness = field.path("freshness");
            if (!freshness.isMissingNode()
                    && (!freshness.isObject()
                            || ("unspecified".equals(freshness.path("mode").asText())
                                    && freshness.has("staleAfterMillis")))) {
                throw new IllegalArgumentException("Invalid freshness settings");
            }
        }
        context.accept(path + "/publication");
        if (view.path("publication").isNull()) {
            throw new IllegalArgumentException("publication must be a policy object when supplied");
        }
    }

    void validate() {
        ConfigurationValidation.validate(this);
    }
}
