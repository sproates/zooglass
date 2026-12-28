/**
 * Maintain live views from several event sources inside your Java application.
 *
 * <p>ZooGlass combines incoming publications into configured views. For example, an
 * order service and a payment service can contribute separate fields to one order summary.
 * Configuration determines which inputs belong together, how updates replace earlier values,
 * and when enough information is present to expose a view. The application supplies events;
 * ZooGlass owns reconciliation, receipts and current snapshots.</p>
 *
 * <p>The embedded runtime runs inside your JVM application and keeps its views in memory
 * or local SQLite storage. Your application supplies events to the runtime. The runtime does not
 * fetch data from external systems itself.</p>
 *
 * <p>Start with the
 * <a href="https://github.com/sproates/zooglass/blob/main/zooglass/embedded/integration-guide.md">integration recipe</a>
 * for source identity, static mapping, configuration choices and acknowledgement decisions.
 * The linked repository guides follow main; check their stated release scope.</p>
 *
 * <h2>Consume every public revision</h2>
 * <p>Use {@link io.zooglass.embedded.EmbeddedRuntime#createWithOutput} with a new SQLite file
 * for one fixed view and one serial worker. Save the feed identity before publishing.
 * Use {@link io.zooglass.embedded.EmbeddedRuntime#reopenWithOutput} on restart.
 * Read the oldest change with {@link io.zooglass.embedded.EmbeddedOutput#peek()},
 * commit its key and work together at the destination, then acknowledge it.
 * Delivery can repeat after a crash. A full queue can block new revisions.
 * See the <a href="https://github.com/sproates/zooglass/blob/main/zooglass/embedded/durable-output.md">worker guide</a>.</p>
 *
 * <h2>Register additional views</h2>
 * <p>Use {@link io.zooglass.embedded.EmbeddedRuntime#registerView(String)}
 * to add definitions over configured sources, available since 0.1.3.
 * Registration creates no backfill. For SQLite, the host retains the expanded startup
 * catalogue and pending registration intent; see the method's recovery contract.</p>
 *
 * <h2>Get the library</h2>
 * <p>Use JDK 25 and the ordinary classpath.
 * The Maven coordinates for this <span id="release-version">@ZOOGLASS_RELEASE_VERSION@</span> version are:</p>
 * <pre id="release-dependency">{@code
 * <dependency>
 *   <groupId>io.zooglass</groupId>
 *   <artifactId>zooglass-embedded</artifactId>
 *   <version>@ZOOGLASS_RELEASE_VERSION@</version>
 * </dependency>
 * }</pre>
 * <p>Maven resolves the JSON, logging and SQLite driver dependencies. Contributors working
 * from a source checkout can use the
 * <a href="https://github.com/sproates/zooglass/tree/main/zooglass/embedded#prepare-and-verify">local preparation instructions</a>.</p>
 *
 * <h2>Run an order summary</h2>
 * <p>Save this complete program as {@code QuickStart.java}. It uses memory, so it creates
 * no database file and loses its state when closed. Both sources use the same order ID;
 * no entity mapping is needed. The summary holds its data until both fields have contributed.</p>
 * <pre>{@code
 * import io.zooglass.embedded.EmbeddedOptions;
 * import io.zooglass.embedded.EmbeddedRuntime;
 *
 * public class QuickStart {
 *     public static void main(String[] args) {
 *         String configuration = """
 *                 {
 *                   "contractVersion": 2,
 *                   "storage": "memory",
 *                   "maxStreams": 16,
 *                   "identityWindow": 32,
 *                   "maxHistoryEntries": 8,
 *                   "delivery": {
 *                     "slowClient": "disconnectOnOverflow",
 *                     "maxQueuedMessages": 8,
 *                     "maxQueuedBytes": 65536
 *                   },
 *                   "sources": [
 *                     {"id": "orders", "epoch": "example-1"},
 *                     {"id": "payments", "epoch": "example-1"}
 *                   ],
 *                   "views": [{
 *                     "id": "summary",
 *                     "publication": {
 *                       "mode": "requireContributions",
 *                       "fields": ["order", "payment"],
 *                       "maxPendingEntities": 8
 *                     },
 *                     "fields": {
 *                       "order": {"sourceId": "orders", "type": "order", "mode": "latestBySequence"},
 *                       "payment": {"sourceId": "payments", "type": "payment", "mode": "latestBySequence"}
 *                     }
 *                   }]
 *                 }
 *                 """;
 *         String order = """
 *                 {"sourceId":"orders","epoch":"example-1","sourceEntityId":"order-100",
 *                  "publicationSequence":1,"type":"order","payload":{"total":19.95}}
 *                 """;
 *         String payment = """
 *                 {"sourceId":"payments","epoch":"example-1","sourceEntityId":"order-100",
 *                  "publicationSequence":1,"type":"payment","payload":{"paid":19.95}}
 *                 """;
 *
 *         try (var runtime = EmbeddedRuntime.open(configuration, EmbeddedOptions.memory(1))) {
 *             System.out.println("Order receipt: " + runtime.publish(order));
 *             System.out.println("After order: " + runtime.snapshot("summary", "order-100").orElseThrow().json());
 *             System.out.println("Payment receipt: " + runtime.publish(payment));
 *             System.out.println("After payment: " + runtime.snapshot("summary", "order-100").orElseThrow().json());
 *         }
 *     }
 * }
 * }</pre>
 * <p>With the dependency above in a Maven project, run this from the directory containing
 * its {@code pom.xml} and {@code QuickStart.java}:</p>
 * <pre>{@code
 * mvn dependency:copy-dependencies -DincludeScope=runtime -DoutputDirectory=lib
 * java --class-path "lib/*" QuickStart.java
 * }</pre>
 * <p>The first receipt has status {@code applied}; its summary snapshot has version 1,
 * {@code status.publication} equal to {@code waiting}, missing field {@code payment},
 * and empty {@code data}. After payment, version 2 is {@code ready}, with this data:</p>
 * <pre>{@code
 * {"order":{"total":19.95},"payment":{"paid":19.95}}
 * }</pre>
 * <p>The program prints full receipts and snapshot envelopes, including status and provenance;
 * JSON member order is not significant. {@code ready} means the configured fields contributed,
 * not that payment was verified or the business transaction is complete. A receipt describes
 * input processing; the snapshot describes the resulting view. In application code, inspect
 * target and field outcomes as well as the overall receipt status before advancing an upstream
 * checkpoint. Memory's {@code applied} receipt is not a durable commit.</p>
 *
 * <h2>From the example to an application</h2>
 * <p>Keep a source's epoch and each entity's publication sequence stable across retries.
 * Retry the same original publication; do not assign a new sequence to disguise a retry.
 * This example uses untracked sources: {@code latestBySequence} selects field updates,
 * but does not prove there are no missing inputs. Select contiguous tracking and use
 * {@link io.zooglass.embedded.EmbeddedRuntime#advanceProgress(String) advanceProgress}
 * when you need explicit completeness evidence.</p>
 * <p>For persistence, change the JSON storage to {@code sqlite} and pass
 * {@link io.zooglass.embedded.EmbeddedOptions#sqlite(java.nio.file.Path,int) EmbeddedOptions.sqlite(path, 1)}.
 * Use an application-owned database and trusted backups, with one runtime owning the file.
 * For ongoing delivery, {@link io.zooglass.embedded.EmbeddedRuntime#subscribe(String,String) subscribe}
 * returns a bounded queue starting with the current snapshot; your application supplies
 * the reader thread. The option's {@code 1} permits one active subscription, not one entity.</p>
 * <ul>
 * <li><a href="https://github.com/sproates/zooglass/tree/main/examples/embedded-orders">Orders walkthrough</a>:
 * entity mapping, receipt inspection, overflow and SQLite recovery.</li>
 * <li><a href="https://github.com/sproates/zooglass/tree/main/examples/embedded-progress">Progress walkthrough</a>:
 * watermarks, gaps and restart.</li>
 * <li><a href="https://github.com/sproates/zooglass/tree/main/examples/embedded-facts">Facts walkthrough</a>:
 * revisions, retractions and retirement.</li>
 * <li><a href="https://github.com/sproates/zooglass/blob/main/zooglass/docs/configuration.md">Configuration reference</a>
 * and <a href="https://github.com/sproates/zooglass/blob/main/zooglass/embedded/README.md">embedded integration guide</a>.
 * Repository links follow main and may describe newer capabilities than this version's API.</li>
 * </ul>
 *
 * <h2>Lifecycle and recovery</h2>
 * <p>Open a runtime with expanded static configuration and matching memory or exclusive local
 * SQLite options. Use try-with-resources to close the runtime and its pull subscriptions.
 * Calls to the runtime are serialised with reconciliation and shutdown. A subscription has
 * one reader; the application supplies that reader's thread and processes snapshots outside
 * the runtime lock. Your application owns the runtime's lifecycle and subscription readers.</p>
 *
 * <p>Publication, progress and retirement return detached, immutable receipts. An overall
 * commit can contain rejected targets: inspect the complete receipt. Processing failure can
 * occur after a commit, so close/reopen and retry the same input before progressing. A runtime
 * transaction is separate from any application transaction. Snapshots are live state, not a
 * durable change log; retirement is not business approval or unlimited audit history.</p>
 *
 * <h2>Supported configuration</h2>
 * <p>Use one trusted JVM owner with configured sources and memory or exclusive local SQLite
 * storage. Add view definitions at startup or through {@code registerView}. Views can contain
 * ordinary and fact fields, with untracked or contiguous-sequence sources. Pull subscriptions use bounded queues and disconnect when a reader falls behind
 * and its queue overflows.</p>
 * <p>The supported application API is {@code io.zooglass.embedded}, used on the ordinary
 * Java classpath. The API is experimental while ZooGlass is pre-1.0. See
 * <a href="https://github.com/sproates/zooglass/blob/main/docs/design/embedded-release.md#what-is-supported">current limits</a>
 * for configuration restrictions and deployment considerations.</p>
 */
package io.zooglass.embedded;
