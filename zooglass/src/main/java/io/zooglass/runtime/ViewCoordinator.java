package io.zooglass.runtime;

import io.zooglass.api.ViewSnapshot;
import io.zooglass.embedded.EmbeddedOutput;
import io.zooglass.logging.ViewerLog;
import io.zooglass.logging.OperationalLog;
import io.zooglass.runtime.StateImage.Receipt;
import io.zooglass.runtime.StateImage.StoredView;
import io.zooglass.runtime.StateImage.StreamState;
import io.zooglass.runtime.StateImage.ViewEntity;
import io.zooglass.strategy.progress.ProgressRejected;
import io.zooglass.strategy.progress.ProgressStrategy;
import io.zooglass.strategy.progress.ProgressStrategySelection;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.JsonNodeFactory;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.TreeMap;
import java.util.function.BiConsumer;
import java.util.function.BiPredicate;
import java.util.function.Consumer;
import java.util.function.Supplier;
import java.util.function.UnaryOperator;

/** Serialises admission, storage commits and snapshot reads. */
public final class ViewCoordinator implements AutoCloseable {

    private final Map<String, String> epochs;
    private final ViewTransitions views;
    private FactRetirementTransitions retirement;
    private boolean factsEnabled;
    private final Map<String, ProgressStrategy> progress;
    private final int maxStreams;
    private final int identityWindow;
    private final int historyLimit;
    private final StateStore storage;
    private final OperationalLog operations;
    private final ReceiptClock clock;
    private final Supplier<AlarmScheduler> alarms;
    private FreshnessRuntime freshness;
    private RuntimeConfiguration configuration;

    public synchronized RuntimeConfiguration.Delivery delivery() {
        return configuration.delivery();
    }

    private final List<Listener> listeners = new ArrayList<>();
    private boolean closed;
    final OutputProfile outputProfile;

    public ViewCoordinator(RuntimeConfiguration configuration) {
        this(configuration, "");
    }

    ViewCoordinator(RuntimeConfiguration configuration, String database) {
        this(configuration, database, ReceiptClock.SYSTEM);
    }

    ViewCoordinator(RuntimeConfiguration configuration, String database, ReceiptClock clock) {
        this(configuration, database, clock, null);
    }

    ViewCoordinator(
            RuntimeConfiguration configuration,
            String database,
            ReceiptClock clock,
            String tenant) {
        this(configuration, database, clock, tenant, SystemAlarmScheduler::new);
    }

    /**
     * Create an owned alarm driver only when freshness is configured, including later registration.
     */
    ViewCoordinator(
            RuntimeConfiguration configuration,
            String database,
            ReceiptClock clock,
            String tenant,
            Supplier<AlarmScheduler> alarms) {
        this(configuration, database, clock, tenant, alarms, OperationalLog.NONE);
    }

    ViewCoordinator(RuntimeConfiguration configuration, String database, ReceiptClock clock, String tenant,
            Supplier<AlarmScheduler> alarms, OperationalLog operations) {
        this(configuration, database, clock, tenant, alarms, operations, null, null, null);
    }

    /** Internal ownership protocol only. The standalone coordinator never escapes to a caller. */
    static OwnedRuntime postgres(HaStaticProfile profile, PostgresState.Connections connections, java.time.Duration lease) {
        return new OwnedRuntime(new HaFactory(profile), connections, lease);
    }

    /** The factory cannot be supplied or substituted by a caller and the owned runtime never exposes it. */
    static final class HaFactory {
        final HaStaticProfile profile;

        private HaFactory(HaStaticProfile profile) {
            this.profile = profile;
        }

        ViewCoordinator build(PostgresState store) {
            return new ViewCoordinator(profile.configuration(), "", ReceiptClock.SYSTEM, profile.tenant(),
                    SystemAlarmScheduler::new, OperationalLog.NONE, profile, store, null);
        }
    }

    static ViewCoordinator recording(RuntimeConfiguration configuration, String database,
            OutputProfile.Opening output) {
        return new ViewCoordinator(configuration, database, ReceiptClock.SYSTEM, null,
                SystemAlarmScheduler::new, OperationalLog.NONE, null, null, Objects.requireNonNull(output));
    }

    private ViewCoordinator(RuntimeConfiguration configuration, String database, ReceiptClock clock, String tenant,
            Supplier<AlarmScheduler> alarms, OperationalLog operations, HaStaticProfile profile,
            PostgresState postgres, OutputProfile.Opening output) {
        outputProfile = output == null ? null : output.profile;
        this.operations = operations;
        this.clock = Objects.requireNonNull(clock);
        this.alarms = Objects.requireNonNull(alarms);
        this.configuration = configuration;
        if (profile == null) configuration.validate();
        factsEnabled = configuration.tracksFacts();
        epochs = new HashMap<>();
        configuration.sources().forEach(source -> epochs.put(source.id(), source.epoch()));
        views = new ViewTransitions(configuration);
        retirement = new FactRetirementTransitions(configuration, views.byId());
        var policies = new HashMap<String, ProgressStrategy>();
        configuration
                .sources()
                .forEach(
                        source -> {
                            var settings = source.progress();
                            policies.put(
                                    source.id(),
                                    ProgressStrategySelection.select(
                                            settings.mode(),
                                            settings.startSequence(),
                                            settings.maxReceivedRanges(),
                                            settings.maxMissingRanges()));
                        });
        progress = Map.copyOf(policies);
        maxStreams = configuration.maxStreams();
        identityWindow = configuration.identityWindow();
        historyLimit = configuration.maxHistoryEntries();
        freshness =
                configuration.tracksAge()
                        ? new FreshnessRuntime(views.byId(), clock, this::expire, alarms.get())
                        : null;
        try {
            if (profile != null) {
                storage = Objects.requireNonNull(postgres);
            } else if (configuration.storage().equals("sqlite")) {
                storage =
                        new SqliteState(
                                database,
                                configuration,
                                freshness == null ? UnaryOperator.identity() : freshness::recover,
                                tenant, operations, output);
            } else {
                storage = new InMemoryState();
                if (freshness != null) {
                    storage.install(freshness.recover(storage.current()));
                }
            }
        } catch (RuntimeException | Error failure) {
            if (configuration.storage().equals("sqlite")) operations.startupStorageFailed();
            if (freshness != null) {
                try {
                    freshness.close();
                } catch (RuntimeException | Error cleanupFailure) {
                    if (failure != cleanupFailure) failure.addSuppressed(cleanupFailure);
                }
            }
            throw failure;
        }
        try {
            if (freshness != null) {
                freshness.arm();
            }
        } catch (RuntimeException | Error failure) {
            try {
                close();
            } catch (RuntimeException | Error cleanupFailure) {
                if (failure != cleanupFailure) failure.addSuppressed(cleanupFailure);
            }
            throw failure;
        }
    }

    public synchronized PublicationOutcome apply(Publication event) {
        return apply(event, null);
    }

    /** Optional production decision evidence; unsupported configurations fail before mutation. */
    public synchronized ExplainedPublication applyExplained(Publication event) {
        PublicationExplanationSupport.requireSupported(configuration);
        var explanation = new PublicationExplanation();
        var outcome = apply(event, explanation);
        return explanation.complete(outcome);
    }

    private PublicationOutcome apply(Publication event, PublicationExplanation explanation) {
        expire();
        StateImage state = storage.current();
        String epoch = epochs.get(event.sourceId());

        if (epoch == null) {
            return rejected(event, "unknownSource");
        }
        if (!epoch.equals(event.epoch())) {
            return rejected(event, "unknownEpoch");
        }

        if (event.fact() != null && !factsEnabled) {
            return rejected(event, "factsNotConfigured");
        }
        StreamState stream = state.streams().get(event.stream());
        if (stream == null && state.streams().size() >= maxStreams) {
            return rejected(event, "streamLimit");
        }
        if (stream != null && event.publicationSequence() < stream.floor()) {
            return rejected(event, "outsideRetention");
        }

        Object content = PublicationJson.content(event.payload());
        Receipt previous =
                stream == null ? null : stream.receipts().get(event.publicationSequence());
        if (previous != null) {
            if (!Objects.equals(previous.fact(), event.fact())
                    || !previous.type().equals(event.type())
                    || !PublicationJson.content(previous.content()).equals(content)) {
                return rejected(event, "identityConflict");
            }
            return new PublicationOutcome(
                    "duplicate",
                    storage.durable() ? "alreadyCommitted" : "alreadyApplied",
                    event.stream(),
                    event.publicationSequence(),
                    previous.version(),
                    List.of(),
                    previous.targets());
        }

        try {
            FactOrigins.validate(event, state, views.byId());
            return stageAndInstall(event, stream, explanation);
        } catch (OutputRecord.Refused refusal) {
            return rejected(event, refusal.getMessage());
        } catch (FactRejected exception) {
            return new PublicationOutcome(
                    "rejected",
                    exception.reason(),
                    event.stream(),
                    event.publicationSequence(),
                    state.version(),
                    List.of(),
                    exception.targets());
        } catch (ProgressRejected exception) {
            return rejected(event, exception.reason());
        } catch (ViewTransitions.PendingLimit exception) {
            return rejected(event, "pendingViewLimit");
        } catch (BoundView.CapacityExceeded exception) {
            return rejected(event, "historyLimit");
        }
    }

    private PublicationOutcome stageAndInstall(
            Publication event, StreamState stream, PublicationExplanation explanation) {
        StateImage state = storage.current();
        long version = Math.incrementExact(state.version());
        JsonNode contribution =
                JsonNodeFactory.instance
                        .objectNode()
                        .put("publicationSequence", event.publicationSequence())
                        .set("payload", event.payload().deepCopy());
        long floor =
                Math.max(
                        stream == null ? 1 : stream.floor(),
                        event.publicationSequence() - identityWindow + 1);
        var strategy = progress.get(event.sourceId());
        var nextProgress =
                strategy.receive(
                        stream == null ? strategy.initial() : stream.progress(),
                        event.publicationSequence(),
                        floor);
        var streams = new HashMap<>(state.streams());
        streams.put(
                event.stream(),
                new StreamState(
                        floor, stream == null ? Map.of() : stream.receipts(), nextProgress));
        var sample = clock.sample();
        var staged =
                views.stage(
                        state,
                        streams,
                        event.stream(),
                        event,
                        contribution,
                        historyLimit,
                        version,
                        sample.wall(),
                        explanation);

        var receipts = new TreeMap<Long, Receipt>();
        if (stream != null) {
            receipts.putAll(stream.receipts());
        }
        receipts.headMap(floor).clear();
        receipts.put(
                event.publicationSequence(),
                new Receipt(
                        event.type(),
                        event.payload().deepCopy(),
                        version,
                        staged.targets(),
                        event.fact()));
        streams.put(event.stream(), new StreamState(floor, Map.copyOf(receipts), nextProgress));

        // Build the response before the one installation point. No staged object escapes.
        var result =
                new PublicationOutcome(
                        storage.durable() ? "committed" : "applied",
                        configuration.storage(),
                        event.stream(),
                        event.publicationSequence(),
                        version,
                        staged.changedViews(),
                        staged.targets());
        if (explanation != null) {
            explanation.prepare(result);
        }
        install(state, version, streams, staged, sample);
        return result;
    }

    synchronized ProgressOutcome advance(ProgressControl control) {
        expire();
        var state = storage.current();
        String epoch = epochs.get(control.sourceId());
        if (epoch == null) {
            return rejected(control, "unknownSource");
        }
        if (!epoch.equals(control.epoch())) {
            return rejected(control, "unknownEpoch");
        }
        var stream = state.streams().get(control.stream());
        if (stream == null && state.streams().size() >= maxStreams) {
            return rejected(control, "streamLimit");
        }
        var strategy = progress.get(control.sourceId());
        var previous = stream == null ? strategy.initial() : stream.progress();
        if (previous != null
                && previous.watermarkThrough() != null
                && control.throughSequence() == previous.watermarkThrough()) {
            return new ProgressOutcome(
                    "duplicate",
                    storage.durable() ? "alreadyCommitted" : "alreadyApplied",
                    control,
                    previous.watermarkVersion(),
                    List.of());
        }
        try {
            long version = Math.incrementExact(state.version());
            long floor = stream == null ? 1 : stream.floor();
            var nextProgress =
                    strategy.advance(previous, control.throughSequence(), version, floor);
            var streams = new HashMap<>(state.streams());
            streams.put(
                    control.stream(),
                    new StreamState(
                            floor, stream == null ? Map.of() : stream.receipts(), nextProgress));
            var sample = clock.sample();
            var staged =
                    views.stage(
                            state,
                            streams,
                            control.stream(),
                            null,
                            null,
                            historyLimit,
                            version,
                            sample.wall());
            var result =
                    new ProgressOutcome(
                            storage.durable() ? "committed" : "applied",
                            configuration.storage(),
                            control,
                            version,
                            staged.changedViews());
            install(state, version, streams, staged, sample);
            return result;
        } catch (ProgressRejected rejection) {
            return rejected(control, rejection.reason());
        }
    }

    synchronized FactRetirementOutcome retire(FactRetirement control) {
        expire();
        var state = storage.current();
        try {
            long version = Math.incrementExact(state.version());
            var result = retirement.stage(state, control, version);
            if (result.staged() == null) {
                return new FactRetirementOutcome(
                        "factRetirement",
                        "unchanged",
                        null,
                        control,
                        state.version(),
                        result.floors(),
                        List.of());
            }
            install(state, version, result.streams(), result.staged(), clock.sample());
            return new FactRetirementOutcome(
                    "factRetirement",
                    storage.durable() ? "committed" : "applied",
                    null,
                    control,
                    version,
                    result.floors(),
                    result.staged().changedViews());
        } catch (FactRejected failure) {
            return FactRetirementOutcome.rejected(control, state.version(), failure.reason());
        }
    }

    private void install(
            StateImage old,
            long version,
            Map<Publication.StreamKey, StreamState> streams,
            ViewTransitions.Result staged,
            ReceiptClock.Sample sample) {
        var next =
                new StateImage(
                        version,
                        Map.copyOf(streams),
                        staged.views(),
                        freshness == null ? null : FreshnessRuntime.highWater(old, sample.wall()));
        if (freshness == null) {
            if (outputProfile == null) {
                storage.install(next);
            } else {
                outputStore().installOutput(next, outputSnapshot(next, staged));
            }
            publishChanges(old, storage.current(), staged.touched());
            return;
        }
        var deadlines = freshness.plan(old, next, staged.touched(), sample.after());
        freshness.install(storage, old, next, sample);
        freshness.installed(deadlines);
        publishChanges(old, storage.current(), staged.touched());
    }

    synchronized EmbeddedOutput.Status outputStatus() {
        return outputStore().outputStatus();
    }

    synchronized Optional<EmbeddedOutput.Change> peekOutput() {
        return outputStore().peekOutput();
    }

    synchronized void acknowledgeOutput(long offset) {
        outputStore().acknowledgeOutput(offset);
    }

    private SqliteState outputStore() {
        if (outputProfile == null) throw new UnsupportedOperationException("Output is disabled");
        return (SqliteState) storage;
    }

    private ViewSnapshot outputSnapshot(StateImage next, ViewTransitions.Result staged) {
        if (staged.touched().isEmpty()) return null;
        if (staged.touched().size() != 1) throw new IllegalStateException("Expected one output target");
        var key = staged.touched().getFirst();
        if (next.views().get(key).version() != next.version()) return null;
        return project(next, key.viewId(), key.entityId()).orElseThrow();
    }

    private synchronized void expire() {
        if (!closed && freshness != null) {
            var previous = storage.current();
            var touched = freshness.reconcile(storage);
            publishChanges(previous, storage.current(), touched);
        }
    }

    private ProgressOutcome rejected(ProgressControl control, String reason) {
        return new ProgressOutcome(
                "rejected", reason, control, storage.current().version(), List.of());
    }

    public synchronized Optional<Snapshot> snapshot(String viewId, String entityId) {
        expire();
        return snapshotOf(storage.current(), viewId, entityId);
    }

    /** Project the installed state without reconciling freshness or sampling the clock. */
    synchronized Optional<Snapshot> installedSnapshot(String viewId, String entityId) {
        return snapshotOf(storage.current(), viewId, entityId);
    }

    /** An independently mutable public result, projected directly from the installed values. */
    public synchronized Optional<ViewSnapshot> projectedSnapshot(String viewId, String entityId) {
        expire();
        return project(storage.current(), viewId, entityId);
    }

    /** Status or value conversion failed after the coordinator acquired the installed image. */
    public static final class SnapshotProjectionFailure extends RuntimeException {
        private SnapshotProjectionFailure(RuntimeException cause) {
            super("Could not project public snapshot", cause);
        }
    }

    private Optional<ViewSnapshot> project(StateImage image, String viewId, String entityId) {
        return project(views, image, viewId, entityId);
    }

    static Optional<ViewSnapshot> project(ViewTransitions views, StateImage image, String viewId, String entityId) {
        try {
            return snapshotWithData(views, image, viewId, entityId, UnaryOperator.identity()).map(ViewSnapshot::from);
        } catch (RuntimeException failure) {
            throw new SnapshotProjectionFailure(failure);
        }
    }

    private Optional<Snapshot> snapshotOf(StateImage state, String viewId, String entityId) {
        return snapshotWithData(
                views, state, viewId, entityId,
                data -> {
                    Map<String, JsonNode> copy = new LinkedHashMap<>();
                    data.forEach((name, retained) -> copy.put(name, retained.deepCopy()));
                    return copy;
                });
    }

    private static Optional<Snapshot> snapshotWithData(
            ViewTransitions views, StateImage state, String viewId, String entityId,
            UnaryOperator<Map<String, JsonNode>> selectData) {
        StoredView stored = state.views().get(new ViewEntity(viewId, entityId));
        var status = views.status(viewId, entityId, stored, state.streams());
        if (status == null) {
            return Optional.empty();
        }
        return Optional.of(
                new Snapshot(
                        viewId,
                        entityId,
                        stored == null ? 0 : stored.version(),
                        selectData.apply(stored == null ? Map.of() : stored.data()),
                        stored == null ? Map.of() : stored.provenance(),
                        status));
    }

    /** Called under this monitor. Listeners must only enqueue work, never perform network I/O. */
    public synchronized Runnable listen(Consumer<Snapshot> listener) {
        return listen((viewId, entityId) -> true, listener);
    }

    private record Listener(
            BiPredicate<String, String> interested, BiConsumer<StateImage, ViewEntity> notifyChange) {}

    public synchronized Runnable listen(
            BiPredicate<String, String> interested, Consumer<Snapshot> receive) {
        return register(new Listener(
                interested,
                (image, key) -> snapshotOf(image, key.viewId(), key.entityId()).ifPresent(receive)));
    }

    /**
     * Runs in registration order under the coordinator monitor. Each recipient owns its public
     * result. Only conversion errors call projectionFailed.
     */
    public synchronized Runnable listenProjected(
            BiPredicate<String, String> interested, Consumer<ViewSnapshot> receive,
            BiConsumer<String, String> projectionFailed) {
        return register(new Listener(
                interested,
                (image, key) -> {
                    Optional<ViewSnapshot> projected;
                    try {
                        projected = project(image, key.viewId(), key.entityId());
                    } catch (SnapshotProjectionFailure failure) {
                        projectionFailed.accept(key.viewId(), key.entityId());
                        return;
                    }
                    projected.ifPresent(receive);
                }));
    }

    private Runnable register(Listener listener) {
        listeners.add(listener);
        return () -> {
            synchronized (this) {
                listeners.remove(listener);
            }
        };
    }

    public synchronized boolean containsView(String viewId) {
        return views.byId().containsKey(viewId);
    }

    /** Registration has no backfill; SQLite records the expanded configuration atomically. */
    public synchronized boolean define(RuntimeConfiguration.View definition) {
        return registerView(definition) == ViewRegistration.Result.REGISTERED;
    }

    /** Admission and installation cannot escape this monitor as a stale prepared operation. */
    synchronized ViewRegistration.Result registerView(RuntimeConfiguration.View definition) {
        if (outputProfile != null) throw new UnsupportedOperationException("Output view is fixed");
        if ("postgresql".equals(configuration.storage())) {
            throw new UnsupportedOperationException("Static HA configuration is immutable");
        }
        var admission = ViewRegistration.admit(configuration, definition);
        if (admission.result() != ViewRegistration.Result.REGISTERED) return admission.result();
        installView(definition, admission.configuration());
        return ViewRegistration.Result.REGISTERED;
    }

    private void installView(RuntimeConfiguration.View definition, RuntimeConfiguration next) {
        var binding = ViewTransitions.bind(definition, next.sources());
        var nextRetirement = new FactRetirementTransitions(next, views.byId());
        FreshnessRuntime addedFreshness =
                freshness == null && next.tracksAge()
                        ? new FreshnessRuntime(views.byId(), clock, this::expire, alarms.get())
                        : null;
        try {
            storage.configure(
                    next,
                    addedFreshness == null ? UnaryOperator.identity() : addedFreshness::recover);
        } catch (RuntimeException failure) {
            if (addedFreshness != null) {
                addedFreshness.close();
            }
            throw failure;
        }
        views.add(binding);
        configuration = next;
        retirement = nextRetirement;
        factsEnabled = next.tracksFacts();
        if (addedFreshness != null) {
            freshness = addedFreshness;
            freshness.arm();
        }
    }

    private void publishChanges(StateImage before, StateImage after, List<ViewEntity> touched) {
        if (listeners.isEmpty() || before == after) {
            return;
        }
        for (var key : touched) {
            var previous = before.views().get(key);
            if (previous != null && previous.version() == after.views().get(key).version()) {
                continue;
            }
            for (var listener : List.copyOf(listeners)) {
                try {
                    if (listener.interested().test(key.viewId(), key.entityId())) {
                        listener.notifyChange().accept(after, key);
                    }
                } catch (RuntimeException failure) {
                    // Delivery cannot turn a committed publication into an uncommitted one.
                    operations.viewers().deferred(ViewerLog.Event.LISTENER, null);
                }
            }
        }
    }

    private PublicationOutcome rejected(Publication event, String reason) {
        return new PublicationOutcome(
                "rejected",
                reason,
                event.stream(),
                event.publicationSequence(),
                storage.current().version(),
                List.of());
    }

    synchronized boolean healthy() {
        try {
            storage.current();
            return true;
        } catch (IllegalStateException failure) {
            return false;
        }
    }

    public synchronized OperationalLog.Modes operatingModes(boolean protectedAccess) {
        return new OperationalLog.Modes(storage.durable(), protectedAccess,
                configuration.sources().size(), configuration.views().size());
    }

    @Override
    public void close() {
        try {
            closeRuntime();
        } catch (StorageCloseFailure failure) {
            operations.storageCloseFailed();
            throw failure;
        }
    }

    private synchronized void closeRuntime() {
        closed = true;
        listeners.clear();
        try (storage) {
            if (freshness != null) {
                freshness.close();
            }
        }
    }

    public record Snapshot(
            String viewId,
            String entityId,
            long version,
            Map<String, JsonNode> data,
            Map<String, Provenance> provenance,
            ViewStatus.Status status) {}
}
