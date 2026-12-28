package io.zooglass.runtime;

import io.zooglass.embedded.EmbeddedOutput;
import io.zooglass.logging.OperationalLog;

import java.sql.Connection;
import java.sql.SQLException;
import java.util.Optional;

/** Commits a staged image before installing it; any storage failure requires recovery. */
final class SqliteState implements StateStore {

    private final Connection connection;
    private final SqliteOutput output;
    private final SqliteStateRows rows;
    private final OperationalLog operations;
    private StateImage current;
    private boolean available;

    SqliteState(
            String location,
            RuntimeConfiguration configuration,
            java.util.function.UnaryOperator<StateImage> recover) {
        this(location, configuration, recover, null);
    }

    SqliteState(
            String location,
            RuntimeConfiguration configuration,
            java.util.function.UnaryOperator<StateImage> recover,
            String tenant) {
        this(location, configuration, recover, tenant, OperationalLog.NONE);
    }

    SqliteState(String location, RuntimeConfiguration configuration,
            java.util.function.UnaryOperator<StateImage> recover, String tenant, OperationalLog operations) {
        this(location, configuration, recover, tenant, operations, null);
    }

    SqliteState(String location, RuntimeConfiguration configuration,
            java.util.function.UnaryOperator<StateImage> recover, String tenant, OperationalLog operations,
            OutputProfile.Opening opening) {
        this.operations = operations;
        if (tenant != null) {
            if (opening != null) throw new IllegalArgumentException("Output requires unprotected storage");
            StoreTenant.requireTenant(tenant);
        }
        if (location == null || location.isBlank()) {
            throw new IllegalArgumentException("SQLite requires zooglass.database");
        }
        connection = opening == null ? SqliteConnection.open(location) : SqliteConnection.openExisting(location);
        try {
            rows = new SqliteStateRows(connection);
            output = opening == null ? null : new SqliteOutput(connection, opening.profile);
            SqliteConnection.configure(connection, output != null && !opening.create ? SqliteOutput::supports : null);
            connection.setAutoCommit(false);
            boolean bind = output == null && StoreTenant.check(connection, tenant);
            var restored = output == null ? rows.restore(configuration) : output.restore(rows, configuration, opening.create);
            if (bind) {
                StoreTenant.bind(connection, tenant);
            }
            current = output == null ? recover.apply(restored) : restored;
            if (current != restored) {
                rows.writeChanges(restored, current);
            }
            connection.commit();
            available = true;
        } catch (SQLException | RuntimeException failure) {
            closeAfterFailure(failure);
            throw new IllegalStateException("Cannot restore SQLite state", failure);
        } catch (Error failure) {
            closeAfterFailure(failure);
            throw failure;
        }
    }

    @Override
    public StateImage current() {
        if (!available) {
            throw new StorageUnavailable("Storage requires restart recovery", null);
        }
        return current;
    }

    @Override
    public void configure(
            RuntimeConfiguration configuration,
            java.util.function.UnaryOperator<StateImage> prepare) {
        if (output != null) throw new UnsupportedOperationException("Output view is fixed");
        current();
        try {
            rows.restore(configuration);
            var prepared = prepare.apply(current);
            rows.writeChanges(current, prepared);
            connection.commit();
            current = prepared;
        } catch (SQLException | RuntimeException failure) {
            throw unavailable(OperationalLog.StoreOperation.REGISTER,
                    "Could not persist view registration; restart required", failure);
        }
    }

    @Override
    public void install(StateImage next) {
        if (output != null) throw new IllegalStateException("Output projection required");
        commit(next, null);
    }

    void installOutput(StateImage next, io.zooglass.api.ViewSnapshot snapshot) {
        current();
        commit(next, snapshot == null ? null : output.prepare(snapshot));
    }

    EmbeddedOutput.Status outputStatus() {
        current();
        return output.status();
    }

    Optional<EmbeddedOutput.Change> peekOutput() {
        current();
        try {
            return output.peek();
        } catch (SQLException | RuntimeException failure) {
            throw unavailable(OperationalLog.StoreOperation.INSTALL, "Cannot read output; restart required", failure);
        }
    }

    void acknowledgeOutput(long offset) {
        current();
        try {
            output.acknowledge(offset);
            connection.commit();
        } catch (SQLException | RuntimeException failure) {
            throw unavailable(OperationalLog.StoreOperation.INSTALL, "Output commit uncertain; restart required", failure);
        }
    }

    private void commit(StateImage next, byte[] record) {
        current();
        try {
            rows.writeChanges(current, next);
            if (record != null) output.append(record);
            connection.commit();
            // The prepared image needs no further allocation or transformation.
            current = next;
        } catch (SQLException | RuntimeException failure) {
            throw unavailable(OperationalLog.StoreOperation.INSTALL, "Storage failed; restart required", failure);
        }
    }

    private StorageUnavailable unavailable(OperationalLog.StoreOperation operation, String message, Exception failure) {
        available = false;
        operations.storageLost(operation);
        closeAfterFailure(failure);
        return new StorageUnavailable(message, failure);
    }

    private void closeAfterFailure(Throwable failure) {
        try {
            if (!connection.getAutoCommit()) {
                connection.rollback();
            }
        } catch (SQLException rollbackFailure) {
            failure.addSuppressed(rollbackFailure);
        }
        try {
            connection.close();
        } catch (SQLException closeFailure) {
            failure.addSuppressed(closeFailure);
        }
    }

    @Override
    public boolean durable() {
        return true;
    }

    @Override
    public void close() {
        available = false;
        try {
            connection.close();
        } catch (SQLException failure) {
            throw new StorageCloseFailure(failure);
        }
    }
}
