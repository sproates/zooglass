package io.zooglass.delivery;

import com.sun.management.ThreadMXBean;
import java.lang.management.ManagementFactory;
import java.util.Map;

import static io.zooglass.delivery.ProjectionFixture.require;

/** Both sampled threads stay alive until the batch's last read. */
final class ProjectionCounters {
    private static final ThreadMXBean THREADS = ManagementFactory.getPlatformMXBean(ThreadMXBean.class);

    static void enable() {
        require(THREADS != null && THREADS.isThreadCpuTimeSupported()
                        && THREADS.isThreadAllocatedMemorySupported(),
                "Thread counters required");
        THREADS.setThreadCpuTimeEnabled(true);
        THREADS.setThreadAllocatedMemoryEnabled(true);
    }

    record Sample(long submitterCpu, long writerCpu, long submitterAllocation, long writerAllocation) {
        Sample {
            require(submitterCpu >= 0 && writerCpu >= 0 && submitterAllocation >= 0
                            && writerAllocation >= 0,
                    "Missing or decreasing thread counters");
        }

        static Sample read(long submitter, long writer) {
            return new Sample(THREADS.getThreadCpuTime(submitter), THREADS.getThreadCpuTime(writer),
                    THREADS.getThreadAllocatedBytes(submitter), THREADS.getThreadAllocatedBytes(writer));
        }

        Sample minus(Sample start) {
            return new Sample(Math.subtractExact(submitterCpu, start.submitterCpu),
                    Math.subtractExact(writerCpu, start.writerCpu),
                    Math.subtractExact(submitterAllocation, start.submitterAllocation),
                    Math.subtractExact(writerAllocation, start.writerAllocation));
        }

        void report(Map<String, Object> result, long submitter, long writer) {
            result.put("submitterThreadId", submitter);
            result.put("writerThreadId", writer);
            result.put("threadCpuNanos", Map.of(submitter, submitterCpu, writer, writerCpu));
            result.put("threadAllocatedBytes",
                    Map.of(submitter, submitterAllocation, writer, writerAllocation));
            result.put("cpuNanos", Math.addExact(submitterCpu, writerCpu));
            result.put("allocatedBytes", Math.addExact(submitterAllocation, writerAllocation));
        }
    }

    static long gcCount() {
        long total = 0;
        for (var collector : ManagementFactory.getGarbageCollectorMXBeans()) {
            long count = collector.getCollectionCount();
            require(count >= 0, "Missing GC counter");
            total = Math.addExact(total, count);
        }
        return total;
    }

    private ProjectionCounters() {}
}
