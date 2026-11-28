package io.zooglass.delivery;

import io.zooglass.runtime.RuntimeConfiguration.OutputExecution;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

/** Only this adapter owns native encoder threads. The deterministic adapter drives the same jobs. */
interface OutputWorkers extends AutoCloseable {
    void execute(Runnable job);
    boolean remove(Runnable job);
    List<Long> threadIds();
    boolean terminated();
    @Override void close();

    final class Native implements OutputWorkers {
        private final List<Long> ids = new ArrayList<>();
        private final ThreadPoolExecutor pool;

        Native(OutputExecution settings) {
            int count = settings.workers();
            var capacity = Math.multiplyExact(settings.maxSessions(), settings.pendingMessagesPerSession());
            var threads = Thread.ofPlatform().daemon(true).name("zooglass-output-encoder-", 0).factory();
            pool = new ThreadPoolExecutor(count, count, 0, TimeUnit.SECONDS,
                    new ArrayBlockingQueue<>(capacity), task -> {
                        var thread = threads.newThread(task);
                        synchronized (ids) { ids.add(thread.threadId()); }
                        return thread;
                    });
            pool.prestartAllCoreThreads();
        }

        public void execute(Runnable job) { pool.execute(job); }
        public boolean remove(Runnable job) { return pool.remove(job); }
        public List<Long> threadIds() { synchronized (ids) { return List.copyOf(ids); } }
        public boolean terminated() { return pool.isTerminated(); }

        public void close() {
            pool.shutdownNow();
            try {
                if (!pool.awaitTermination(3, TimeUnit.SECONDS))
                    throw new IllegalStateException("Output encoders failed to stop");
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
                throw new IllegalStateException("Interrupted while stopping output encoders", interrupted);
            }
        }
    }
}
