package io.zooglass.delivery;

import io.zooglass.access.AccessGrant;
import io.zooglass.access.ActiveViewGrants;
import io.zooglass.access.AdmissionAccess;
import io.zooglass.access.GrantRenewals;
import io.zooglass.access.ViewResource;
import io.zooglass.access.ViewerHandshake;
import io.zooglass.runtime.RuntimeConfiguration.Delivery;
import io.zooglass.runtime.ViewCoordinator;

import io.zooglass.logging.OperationalLog;
import io.zooglass.logging.ViewerLog;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.WebSocketSession;

import tools.jackson.databind.ObjectMapper;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.RejectedExecutionException;
import java.util.function.BooleanSupplier;
import java.util.function.Function;

/** Enqueues committed snapshots and subscription replies under the coordinator monitor. */
@io.zooglass.runtime.StandaloneDeployment
@Component
public class SnapshotBroadcaster implements AutoCloseable {

    private static final CloseStatus slowClientCloseStatus =
            new CloseStatus(1013, "Live view client is too slow");

    private final ObjectMapper objectMapper;
    private final ViewCoordinator coordinator;
    private final Delivery settings;
    private final Runnable detach;
    private final ParallelOutput parallel;
    private final PreparedOutputCodec codec;
    private final ActiveViewGrants grants;
    private final GrantRenewals renewals;
    private final DeliveryDriver driver;
    private final ViewerLog log;
    private final SubscriptionIndex subscriptions = new SubscriptionIndex();
    private final Map<WebSocketSession, OutboundWriter> writersBySession = new LinkedHashMap<>();
    private boolean closed;
    private boolean shutdownComplete;

    public SnapshotBroadcaster(ObjectMapper objectMapper, ViewCoordinator coordinator) {
        this(objectMapper, coordinator, new AdmissionAccess());
    }

    public SnapshotBroadcaster(
            ObjectMapper objectMapper, ViewCoordinator coordinator, AdmissionAccess access) {
        this(objectMapper, coordinator, access, new SocketDeliveryDriver());
    }

    @Autowired
    public SnapshotBroadcaster(ObjectMapper objectMapper, ViewCoordinator coordinator,
            AdmissionAccess access, OperationalLog operations) {
        this(objectMapper, coordinator, access, new SocketDeliveryDriver(operations.viewers()), operations.viewers());
    }

    SnapshotBroadcaster(
            ObjectMapper objectMapper,
            ViewCoordinator coordinator,
            AdmissionAccess access,
            DeliveryDriver driver) {
        this(objectMapper, coordinator, access, driver, ViewerLog.NONE);
    }

    SnapshotBroadcaster(ObjectMapper objectMapper, ViewCoordinator coordinator, AdmissionAccess access,
            DeliveryDriver driver, ViewerLog log) {
        this(objectMapper, coordinator, access, driver, log, null);
    }

    SnapshotBroadcaster(ObjectMapper objectMapper, ViewCoordinator coordinator, AdmissionAccess access,
            DeliveryDriver driver, ViewerLog log, OutputWorkers controlledWorkers) {
        this.log = log;
        this.driver = driver;
        this.grants =
                access.protectedMode()
                        ? new ActiveViewGrants(access, this::requestAccessClose)
                        : null;
        this.objectMapper = objectMapper;
        this.coordinator = coordinator;
        this.settings = coordinator.delivery();
        if (settings.execution().parallelOutput()) {
            codec = new PreparedOutputCodec(objectMapper, settings.execution());
            var workers = controlledWorkers == null ? new OutputWorkers.Native(settings.execution()) : controlledWorkers;
            parallel = new ParallelOutput(settings.execution(), codec, workers, grants, this::outputFailed);
        } else {
            codec = null;
            parallel = null;
        }
        this.detach = coordinator.listen(subscriptions::hasRecipients, this::sendUpdate);
        this.renewals = grants == null ? null : new GrantRenewals(grants);
    }

    public void registerSession(WebSocketSession session) {
        synchronized (coordinator) {
            if (closed) throw new IllegalStateException("Delivery is closed");
            if (parallel != null && !parallel.available(session)) {
                defer(ViewerLog.Event.SESSION_LIMIT, session);
                requestClose(session, ParallelOutput.OVERLOADED);
                return;
            }
            if (grants != null) {
                var identity =
                        (ViewerHandshake.Identity)
                                session.getAttributes().get(ViewerHandshake.IDENTITY);
                grants.register(session, identity);
            }
            var writer = writersBySession.computeIfAbsent(
                    session,
                    ignored ->
                            new OutboundWriter(
                                    session,
                                    driver,
                                    settings,
                                    (failedWriter, failure) ->
                                            handleWriteFailure(session, failedWriter, failure),
                                    grants));
            if (parallel != null) parallel.register(session, writer);
        }
    }

    public enum Admission {
        ADMITTED,
        UNKNOWN_VIEW,
        REFUSED,
        FAILED
    }

    public boolean subscribe(WebSocketSession session, String viewId, String entityId) {
        return subscribe(session, viewId, entityId, () -> true) != Admission.UNKNOWN_VIEW;
    }

    public Admission subscribe(
            WebSocketSession session, String viewId, String entityId, BooleanSupplier permitted) {
        return subscribe(session, viewId, entityId, permitted, null);
    }

    public Admission subscribe(WebSocketSession session, ViewResource resource, AccessGrant grant) {
        return subscribe(
                session,
                resource.viewId(),
                resource.entityId(),
                () -> grant.permits(resource),
                grant);
    }

    private Admission subscribe(
            WebSocketSession session,
            String viewId,
            String entityId,
            BooleanSupplier permitted,
            AccessGrant grant) {
        synchronized (coordinator) {
            if (parallel != null && !parallel.registered(session)) return Admission.FAILED;
            if (!permitted.getAsBoolean()) {
                return Admission.REFUSED;
            }
            var snapshot = coordinator.snapshot(viewId, entityId);
            if (snapshot.isEmpty()) {
                return permitted.getAsBoolean() ? Admission.UNKNOWN_VIEW : Admission.REFUSED;
            }
            List<OutboundQueue.Frame> opening;
            try {
                if (parallel != null) OutputCapture.check(snapshot.orElseThrow(), settings.execution());
                opening =
                        settings.recovery().openingMessages(snapshot.orElseThrow()).stream()
                                .map(this::frame)
                                .toList();
            } catch (RuntimeException failure) {
                if (parallel != null) {
                    preparationFailed(session, 2, failure, ViewerLog.Event.OPENING);
                    return Admission.FAILED;
                }
                defer(ViewerLog.Event.OPENING, session);
                removeSession(session);
                return Admission.FAILED;
            }
            // Preparation may take time. Admit the ack and baseline only under a current grant.
            if (!permitted.getAsBoolean()) {
                return Admission.REFUSED;
            }
            if (grants != null
                    && (grant == null
                            || !grants.admit(session, new ViewResource(viewId, entityId), grant))) {
                return Admission.REFUSED;
            }
            subscriptions.add(session, viewId, entityId);
            var admitted = scoped(session, new ViewResource(viewId, entityId), opening);
            protectedFrames(session, admitted);
            return Admission.ADMITTED;
        }
    }

    public void refuseSubscription(
            WebSocketSession session, String viewId, String entityId, String code) {
        if (grants != null && grants.refuse(session, new ViewResource(viewId, entityId))) {
            return;
        }
        synchronized (coordinator) {
            if (subscriptions.recipients(viewId, entityId).containsKey(session)) {
                closeAccess(session);
            } else {
                send(session, new AccessError("error", code));
            }
        }
    }

    private void requestAccessClose(WebSocketSession session) {
        // Grants are already invalidated. Never make expiry scans or policy workers
        // wait for coordinator work while removing delivery state.
        try {
            driver.execute(() -> closeAccess(session));
        } catch (RejectedExecutionException stopped) {
            // Shutdown has removed memberships and stopped writers already.
            requestClose(session, CloseStatus.POLICY_VIOLATION);
        }
    }

    public void closeAccess(WebSocketSession session) {
        if (grants != null) {
            grants.remove(session);
        }
        synchronized (coordinator) {
            removeSession(session);
            requestClose(session, CloseStatus.POLICY_VIOLATION);
        }
    }

    private record AccessError(String type, String code) {}

    public void unsubscribe(WebSocketSession session, String viewId, String entityId) {
        if (grants != null) {
            grants.remove(session, new ViewResource(viewId, entityId));
        }
        synchronized (coordinator) {
            subscriptions.remove(session, viewId, entityId);
            send(session, new SubscriptionResponse("unsubscribed", viewId, entityId));
        }
    }

    public void removeSession(WebSocketSession session) {
        if (grants != null) {
            grants.remove(session);
        }
        synchronized (coordinator) {
            if (parallel != null) parallel.remove(session);
            OutboundWriter writer = writersBySession.remove(session);
            if (writer != null) {
                writer.stop();
            }

            subscriptions.removeSession(session);
        }
    }

    public void sendError(WebSocketSession session, String message) {
        synchronized (coordinator) {
            send(session, new ClientError("error", message));
        }
    }

    private void sendUpdate(ViewCoordinator.Snapshot snapshot) {
        var recipients = subscriptions.recipients(snapshot.viewId(), snapshot.entityId());
        if (parallel != null) {
            parallel.update(snapshot, recipients);
            return;
        }
        OutboundQueue.Frame shared;
        try {
            shared = frame(ViewUpdate.from(snapshot));
        } catch (RuntimeException exception) {
            log.deferred(ViewerLog.Event.UPDATE, null);
            for (var session : recipients.keySet()) {
                removeSession(session);
                requestClose(session, CloseStatus.SERVER_ERROR);
            }
            return;
        }
        recipients.forEach(
                (session, generation) ->
                        enqueue(
                                session,
                                writer ->
                                        writer.enqueueUpdate(
                                                generation,
                                                scoped(
                                                                session,
                                                                new ViewResource(
                                                                        snapshot.viewId(),
                                                                        snapshot.entityId()),
                                                                List.of(shared))
                                                        .getFirst())));
    }

    private void send(WebSocketSession session, Object message) {
        sendProtected(session, List.of(message));
    }

    private OutboundQueue.Frame frame(Object message) {
        return codec == null ? new OutboundQueue.Frame(objectMapper.writeValueAsString(message)) : codec.encode(message);
    }

    private void protectedFrames(WebSocketSession session, List<OutboundQueue.Frame> frames) {
        if (parallel != null) parallel.protectedFrames(session, frames);
        else enqueue(session, writer -> writer.enqueueProtected(frames));
    }

    private void sendProtected(WebSocketSession session, List<Object> messages) {
        if (parallel != null) {
            if (!parallel.registered(session)) return;
            try {
                protectedFrames(session, scoped(session, null, messages.stream().map(this::frame).toList()));
            } catch (RuntimeException failure) {
                preparationFailed(session, messages.size(), failure, ViewerLog.Event.ENQUEUE);
            }
            return;
        }
        enqueue(
                session,
                writer ->
                        writer.enqueueProtected(
                                scoped(
                                        session,
                                        null,
                                        messages.stream().map(this::frame).toList())));
    }

    private List<OutboundQueue.Frame> scoped(
            WebSocketSession session, ViewResource resource, List<OutboundQueue.Frame> frames) {
        if (grants == null) {
            return frames;
        }
        var lease = grants.capture(session, resource);
        return frames.stream().map(frame -> frame.forLease(lease)).toList();
    }

    private void enqueue(
            WebSocketSession session, Function<OutboundWriter, OutboundQueue.Admission> offer) {
        OutboundWriter writer = writersBySession.get(session);
        if (writer == null || !session.isOpen()) {
            removeSession(session);
            return;
        }

        try {
            var admission = offer.apply(writer);
            if (admission != OutboundQueue.Admission.ACCEPTED) {
                removeSession(session);
                requestClose(
                        session,
                        admission == OutboundQueue.Admission.TOO_LARGE
                                ? CloseStatus.TOO_BIG_TO_PROCESS
                                : slowClientCloseStatus);
                defer(admission == OutboundQueue.Admission.TOO_LARGE ? ViewerLog.Event.TOO_LARGE : ViewerLog.Event.FULL,
                        session);
            }
        } catch (Exception exception) {
            defer(ViewerLog.Event.ENQUEUE, session);
            removeSession(session);
        }
    }

    private void handleWriteFailure(
            WebSocketSession session, OutboundWriter writer, Exception exception) {
        synchronized (coordinator) {
            if (writersBySession.get(session) != writer) {
                return;
            }

            removeSession(session);
            requestClose(session, slowClientCloseStatus);
            defer(ViewerLog.Event.WRITE, session);
        }
    }

    private void preparationFailed(WebSocketSession session, int slots, RuntimeException exception, ViewerLog.Event fallback) {
        if (exception instanceof OutputCapture.Limit) {
            parallel.fail(session, new ParallelOutput.Failure(ParallelOutput.OVERLOADED, ViewerLog.Event.CAPTURE_LIMIT));
            return;
        }
        var failure = exception instanceof PreparedOutputCodec.TooLarge
                ? new ParallelOutput.Failure(ParallelOutput.OVERLOADED, ViewerLog.Event.PREPARED_LIMIT)
                : new ParallelOutput.Failure(CloseStatus.SERVER_ERROR, fallback);
        parallel.failedOperation(session, slots, grants == null ? null : grants.capture(session, null), failure);
    }

    private void outputFailed(WebSocketSession session, OutboundWriter writer, ParallelOutput.Failure failure) {
        writer.stop();
        defer(failure.event(), session);
        // Cleanup must never make an encoder wait for the coordinator. The old writer identifies
        // the exact incarnation if a transport callback cleaned up before this deferred turn.
        try {
            driver.execute(() -> {
                synchronized (coordinator) {
                    if (writersBySession.get(session) != writer) return;
                    removeSession(session);
                    requestClose(session, failure.status());
                }
            });
        } catch (RejectedExecutionException stopped) {
            requestClose(session, failure.status());
        }
    }

    ParallelOutput.Metrics outputMetrics() {
        return parallel == null ? ParallelOutput.Metrics.INLINE : parallel.metrics();
    }

    void resetOutputMetrics() {
        if (parallel != null) parallel.resetMetrics();
    }

    private void defer(ViewerLog.Event event, WebSocketSession session) {
        log.deferred(event, ViewerConnections.reference(log, session));
    }

    private void requestClose(WebSocketSession session, CloseStatus status) {
        driver.closeSession(session, status);
    }

    @Override
    public synchronized void close() {
        if (shutdownComplete) return;
        synchronized (coordinator) {
            if (!closed) {
                closed = true;
                if (renewals != null) renewals.close();
                for (OutboundWriter writer : writersBySession.values()) writer.stop();
                writersBySession.clear();
                subscriptions.clear();
                detach.run();
            }
        }
        try {
            if (parallel != null) parallel.close();
        } finally {
            driver.close();
        }
        shutdownComplete = true;
    }

    private record SubscriptionResponse(String type, String viewId, String entityId) {}

    private record ClientError(String type, String message) {}
}
