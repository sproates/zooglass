package io.zooglass.runtime;

import io.zooglass.api.ViewSnapshot;
import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedOutput;
import io.zooglass.embedded.EmbeddedConfigurationException;
import io.zooglass.embedded.ViewRegistrationResult;
import io.zooglass.embedded.EmbeddedSnapshot;
import io.zooglass.embedded.EmbeddedSubscription;
import io.zooglass.embedded.PublicationReceipt;
import io.zooglass.embedded.ProgressReceipt;
import io.zooglass.embedded.FactRetirementReceipt;
import io.zooglass.embedded.RuntimeCloseException;
import io.zooglass.embedded.RuntimeClosedException;
import io.zooglass.embedded.RuntimeUnavailableException;
import io.zooglass.embedded.SnapshotProjectionException;
import io.zooglass.embedded.SubscriptionClosedException.Reason;

import java.util.List;
import java.util.Objects;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.function.Supplier;

/** Internal bridge. All admission and state transitions use the coordinator monitor. */
public final class EmbeddedRuntimeOwner implements AutoCloseable {
    private enum State { OPEN, FAILED, CLOSING, CLOSED }

    private final ViewCoordinator coordinator;
    private final OwnedAlarms alarms;
    private final EmbeddedSubscriptions subscriptions;
    private State state = State.OPEN;
    private Throwable failure;
    private RuntimeCloseException closeFailure;

    private EmbeddedRuntimeOwner(ViewCoordinator coordinator, OwnedAlarms alarms, int capacity) {
        this.coordinator = coordinator;
        this.alarms = alarms;
        this.subscriptions = new EmbeddedSubscriptions(coordinator, capacity);
    }

    public static EmbeddedRuntimeOwner open(String document, EmbeddedOptions options) {
        var configuration = EmbeddedProfile.validate(document, options);
        String database = options.database() == null ? "" : options.database().toString();
        return openLazy(configuration, database, ReceiptClock.SYSTEM,
                SystemAlarmScheduler::new, options.maxSubscriptions());
    }

    static EmbeddedRuntimeOwner open(
            RuntimeConfiguration configuration, String database, ReceiptClock clock, AlarmScheduler driver) {
        return open(configuration, database, clock, driver, 1);
    }

    static EmbeddedRuntimeOwner open(RuntimeConfiguration configuration, String database,
            ReceiptClock clock, AlarmScheduler driver, int capacity) {
        return open(configuration, database, clock, new OwnedAlarms(driver), capacity);
    }

    static EmbeddedRuntimeOwner openLazy(RuntimeConfiguration configuration, String database,
            ReceiptClock clock, Supplier<AlarmScheduler> factory, int capacity) {
        return open(configuration, database, clock, new OwnedAlarms(factory), capacity);
    }

    private static EmbeddedRuntimeOwner open(RuntimeConfiguration configuration, String database,
            ReceiptClock clock, OwnedAlarms alarms, int capacity) {
        return acquire(() -> new ViewCoordinator(configuration, database, clock, null, alarms::acquire),
                alarms, capacity);
    }

    public static EmbeddedRuntimeOwner createWithOutput(String document, EmbeddedOptions options,
            EmbeddedOutput.Options output) {
        return openOutput(document, options, output, UUID.randomUUID(), true);
    }

    public static EmbeddedRuntimeOwner reopenWithOutput(String document, EmbeddedOptions options,
            EmbeddedOutput.Options output, UUID feedId) {
        return openOutput(document, options, output, feedId, false);
    }

    private static EmbeddedRuntimeOwner openOutput(String document, EmbeddedOptions options,
            EmbeddedOutput.Options output, UUID feedId, boolean create) {
        var configuration = EmbeddedProfile.validate(document, options);
        if (output == null) throw new IllegalArgumentException("Output options are required");
        var profile = new OutputProfile(feedId, output.consumer(), output.maxRecords(),
                output.maxBytes(), output.maxRecordBytes());
        OutputProfile.validate(configuration);
        return acquire(() -> create ? profile.create(options.database(), configuration)
                        : profile.reopen(options.database(), configuration),
                new OwnedAlarms(SystemAlarmScheduler::new), options.maxSubscriptions());
    }

    private static EmbeddedRuntimeOwner acquire(Supplier<ViewCoordinator> open, OwnedAlarms alarms, int capacity) {
        try {
            var owner = new EmbeddedRuntimeOwner(open.get(), alarms, capacity);
            alarms.started.complete(owner);
            return owner;
        } catch (RuntimeException | Error problem) {
            alarms.started.complete(null);
            alarms.finish(problem);
            if (problem instanceof Error error) throw error;
            throw new RuntimeUnavailableException(problem);
        }
    }

    public void requireOutput() {
        synchronized (coordinator) {
            requireOpen();
            if (coordinator.outputProfile == null) throw new UnsupportedOperationException("Output is disabled");
        }
    }

    public EmbeddedOutput.Status outputStatus() {
        synchronized (coordinator) {
            requireOutput();
            return coordinator.outputStatus();
        }
    }

    public Optional<EmbeddedOutput.Change> peekOutput() {
        synchronized (coordinator) {
            requireOutput();
            try {
                return coordinator.peekOutput();
            } catch (RuntimeException | Error problem) {
                throw fail(problem);
            }
        }
    }

    public void acknowledgeOutput(UUID feedId, long offset) {
        synchronized (coordinator) {
            var status = outputStatus();
            if (!status.feedId().equals(feedId) || offset <= 0) {
                throw new IllegalArgumentException("Expected the original feed and a positive offset");
            }
            if (offset <= status.acknowledged()) return;
            if (status.head() == null || offset != status.head()) {
                throw new IllegalArgumentException("Only the current head can be acknowledged");
            }
            try {
                coordinator.acknowledgeOutput(offset);
            } catch (RuntimeException | Error problem) {
                throw fail(problem);
            }
        }
    }

    public ViewRegistrationResult registerView(String json) {
        synchronized (coordinator) {
            requireOpen();
            if (coordinator.outputProfile != null) throw new UnsupportedOperationException("Output view is fixed");
            RuntimeConfiguration.View definition;
            try {
                definition = EmbeddedViewDefinition.parse(json);
            } catch (EmbeddedConfigurationException invalid) {
                throw invalid;
            } catch (RuntimeException | Error problem) {
                throw fail(problem);
            }
            try {
                return switch (coordinator.registerView(definition)) {
                    case REGISTERED -> ViewRegistrationResult.REGISTERED;
                    case UNCHANGED -> ViewRegistrationResult.UNCHANGED;
                    case CONFLICT -> ViewRegistrationResult.CONFLICT;
                };
            } catch (ViewRegistration.InvalidDefinition invalid) {
                throw new EmbeddedConfigurationException("invalid-configuration", invalid.path(), invalid.getMessage());
            } catch (RuntimeException | Error problem) {
                throw fail(problem);
            }
        }
    }

    public PublicationReceipt publish(String json) {
        synchronized (coordinator) {
            requireOpen();
            Publication publication;
            try {
                publication = PublicationJson.parse(json);
            } catch (RuntimeException malformed) {
                return EmbeddedValues.receipt(PublicationOutcome.malformed());
            }
            try {
                return EmbeddedValues.receipt(coordinator.apply(publication));
            } catch (RuntimeException | Error problem) {
                throw fail(problem);
            }
        }
    }

    public ProgressReceipt advanceProgress(String json) {
        synchronized (coordinator) {
            requireOpen();
            ProgressControl control;
            try {
                control = ProgressControl.parse(json);
            } catch (RuntimeException malformed) {
                return EmbeddedValues.receipt(
                        new ProgressOutcome("rejected", "invalidProgress", null, null, List.of()));
            }
            try {
                return EmbeddedValues.receipt(coordinator.advance(control));
            } catch (RuntimeException | Error problem) {
                throw fail(problem);
            }
        }
    }

    public FactRetirementReceipt retireFacts(String json) {
        synchronized (coordinator) {
            requireOpen();
            FactRetirement control;
            try {
                control = FactRetirement.parse(json);
            } catch (RuntimeException malformed) {
                return EmbeddedValues.receipt(
                        FactRetirementOutcome.rejected(null, null, "invalidFactRetirement"));
            }
            try {
                return EmbeddedValues.receipt(coordinator.retire(control));
            } catch (RuntimeException | Error problem) {
                throw fail(problem);
            }
        }
    }

    public Optional<EmbeddedSnapshot> snapshot(String viewId, String entityId) {
        synchronized (coordinator) {
            requireResource(viewId, entityId);
            return read(viewId, entityId);
        }
    }

    public EmbeddedSubscription subscribe(String viewId, String entityId) {
        synchronized (coordinator) {
            requireResource(viewId, entityId);
            if (!coordinator.containsView(viewId)) throw new IllegalArgumentException("Unknown view");
            subscriptions.requireSlot();
            // Reading can expire retained values. Existing listeners see expiry before this baseline.
            var baseline = read(viewId, entityId).orElseThrow();
            return subscriptions.open(baseline);
        }
    }

    private void requireResource(String viewId, String entityId) {
        requireOpen();
        if (viewId == null || viewId.isBlank() || entityId == null || entityId.isBlank()) {
            throw new IllegalArgumentException("View and entity identifiers are required");
        }
        StoredJson.requireUnicode(viewId);
        StoredJson.requireUnicode(entityId);
    }

    private Optional<EmbeddedSnapshot> read(String viewId, String entityId) {
        Optional<ViewSnapshot> projected;
        try {
            projected = coordinator.projectedSnapshot(viewId, entityId);
        } catch (ViewCoordinator.SnapshotProjectionFailure problem) {
            throw new SnapshotProjectionException(problem);
        } catch (RuntimeException | Error problem) {
            throw fail(problem);
        }
        try {
            return projected.map(EmbeddedValues::snapshot);
        } catch (RuntimeException problem) {
            throw new SnapshotProjectionException(problem);
        }
    }

    private void requireOpen() {
        if (state == State.FAILED) throw new RuntimeUnavailableException(failure);
        if (state != State.OPEN) throw new RuntimeClosedException();
    }

    private RuntimeUnavailableException fail(Throwable problem) {
        markFailed(problem);
        if (problem instanceof Error error) throw error;
        return new RuntimeUnavailableException(problem);
    }

    private void markFailed(Throwable problem) {
        state = State.FAILED;
        failure = problem;
        subscriptions.terminateAll(Reason.RUNTIME_FAILED);
    }

    private void alarm(Runnable wake) {
        synchronized (coordinator) {
            if (state != State.OPEN) return;
            try {
                wake.run();
            } catch (RuntimeException | Error problem) {
                // Scheduled tasks retain their own exceptions. Record the loss before releasing admission.
                markFailed(problem);
                throw problem;
            }
        }
    }

    /** The owner monitor serialises close callers only. An alarm never needs it to finish. */
    @Override
    public synchronized void close() {
        Throwable problem = null;
        synchronized (coordinator) {
            if (state == State.CLOSED) {
                if (closeFailure != null) throw closeFailure;
                return;
            }
            state = State.CLOSING;
            subscriptions.terminateAll(Reason.RUNTIME_CLOSED);
            try {
                coordinator.close();
            } catch (RuntimeException | Error cleanup) {
                problem = cleanup;
            }
        }
        problem = alarms.finish(problem);
        synchronized (coordinator) {
            state = State.CLOSED;
            if (problem != null) {
                closeFailure = new RuntimeCloseException(problem);
                throw closeFailure;
            }
        }
    }

    /**
     * Acquired under the coordinator monitor (or during construction), joined outside it.
     * A recovered deadline may fire before the owner is ready; later registration uses
     * the same ownership and failure-reporting path without creating an idle worker.
     */
    private static final class OwnedAlarms implements AlarmScheduler {
        private final Supplier<AlarmScheduler> factory;
        private AlarmScheduler driver;
        private final CompletableFuture<EmbeddedRuntimeOwner> started = new CompletableFuture<>();
        private boolean stopped;

        OwnedAlarms(AlarmScheduler driver) {
            this.driver = driver;
            // Injected drivers are already owned, even when an untimed configuration never uses them.
            this.factory = () -> driver;
        }

        OwnedAlarms(Supplier<AlarmScheduler> factory) {
            this.factory = Objects.requireNonNull(factory);
        }

        AlarmScheduler acquire() {
            if (stopped) throw new IllegalStateException("Alarm ownership is closed");
            if (driver == null) driver = Objects.requireNonNull(factory.get());
            return this;
        }

        @Override
        public Task schedule(Runnable wake, long delayMillis) {
            return driver.schedule(() -> {
                var owner = started.join();
                if (owner != null) owner.alarm(wake);
            }, delayMillis);
        }

        @Override
        public void close() {
            if (!stopped) {
                stopped = true;
                if (driver != null) driver.close();
            }
        }

        Throwable finish(Throwable primary) {
            // Construction may have failed before the coordinator took ownership of this driver.
            try {
                close();
            } catch (RuntimeException | Error problem) {
                primary = combine(primary, problem);
            }
            if (driver == null) return primary;
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
            boolean interrupted = false;
            try {
                while (true) {
                    long remaining = deadline - System.nanoTime();
                    try {
                        if (remaining > 0 && driver.awaitTermination(remaining, TimeUnit.NANOSECONDS)) {
                            return primary;
                        }
                        return combine(primary, new TimeoutException("Alarm worker did not stop within five seconds"));
                    } catch (InterruptedException retry) {
                        interrupted = true;
                    }
                }
            } catch (RuntimeException | Error problem) {
                return combine(primary, problem);
            } finally {
                if (interrupted) Thread.currentThread().interrupt();
            }
        }

        private static Throwable combine(Throwable primary, Throwable next) {
            if (primary == null) return next;
            if (primary != next) primary.addSuppressed(next);
            return primary;
        }
    }
}
