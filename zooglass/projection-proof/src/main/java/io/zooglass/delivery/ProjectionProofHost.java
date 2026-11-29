package io.zooglass.delivery;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import static io.zooglass.delivery.ProjectionFixture.require;

/** One prepared JVM runs one fixed slot. The external runner owns the schedule and deadlines. */
public final class ProjectionProofHost {
    private static final List<String> SHAPES =
            List.of("balanced-history", "hot-history", "balanced-latest");
    private static final int WARMUP_BATCHES = 4;

    private ProjectionProofHost() {}

    public static void main(String[] args) throws Exception {
        if (args.length == 1 && args[0].equals("--verify")) {
            for (String shape : SHAPES) {
                var result = correctnessBatch(shape);
                System.out.println(shape + " verified: " + result.get("receipts") + " receipts, "
                        + result.get("frames") + " frames, " + result.get("snapshots")
                        + " terminal snapshots");
            }
            return;
        }
        require(args.length == 3 && SHAPES.contains(args[0])
                        && List.of("original", "projected").contains(args[1]),
                "Expected shape arm output.json or --verify");
        int processors = Runtime.getRuntime().availableProcessors();
        require(processors >= 4, "At least four logical CPUs required");
        ProjectionCounters.enable();
        var fixture = new ProjectionFixture(args[0]);
        int measuredBatches = fixture.shape.equals("balanced-latest") ? 256 : 128;
        var batches = new ArrayList<Map<String, Object>>(measuredBatches);
        long origin = System.nanoTime();
        long processGcStart = ProjectionCounters.gcCount();
        for (int i = -WARMUP_BATCHES; i < measuredBatches; i++) {
            var result = new ProjectionBatch(fixture).run(ProjectionFixture.MEASURED, i, origin, true);
            if (i >= 0) {
                batches.add(result);
            }
        }
        var report = new LinkedHashMap<String, Object>();
        report.put("format", "projection-cost-process/v1");
        report.put("shape", fixture.shape);
        report.put("arm", args[1]);
        report.put("java", System.getProperty("java.runtime.version"));
        report.put("processors", processors);
        report.put("warmupBatches", WARMUP_BATCHES);
        report.put("measuredBatches", measuredBatches);
        for (String field : List.of("elapsedNanos", "cpuNanos", "allocatedBytes", "gcCollections")) {
            long total = 0;
            for (var batch : batches) {
                total = Math.addExact(total, (long) batch.get(field));
            }
            report.put(field, total);
        }
        long processGcDelta = Math.subtractExact(ProjectionCounters.gcCount(), processGcStart);
        require(processGcDelta >= (long) report.get("gcCollections"), "Inconsistent process GC count");
        report.put("processGcCollections", processGcDelta);
        boolean valid = (long) report.get("elapsedNanos") >= TimeUnit.SECONDS.toNanos(1);
        report.put("status", valid ? "valid" : "inconclusive");
        report.put("reason", valid ? "complete" : "measuredDurationBelowOneSecond");
        report.put("batches", batches);
        byte[] bytes = ProjectionFixture.JSON.writeValueAsBytes(report);
        require(bytes.length <= 4 * 1024 * 1024, "Process report exceeds limit");
        Files.write(Path.of(args[2]), bytes, StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE);
    }

    static Map<String, Object> correctnessBatch(String shape) throws Exception {
        return new ProjectionBatch(new ProjectionFixture(shape)).run(ProjectionFixture.MEASURED, 0, 0, false);
    }
}
