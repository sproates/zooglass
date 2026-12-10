# Expose an embedded view from your application

Embedding makes ZooGlass part of your application. The application still owns HTTP,
authentication and browser delivery. This example shows that boundary with a complete
local HTTP application: it publishes one order, exposes its snapshot and serves a
small page that reads it on demand.

This is a snapshot example, not a streaming server. It deliberately uses a fixed
view/entity and loopback binding so the integration is easy to inspect. It provides
no authentication and must remain a local tutorial. For an application deployment,
use your existing web framework and access policy.

## Run the example

Use Java 25 and the dependencies prepared in the [embedded quick start](getting-started.md).
Save this as `EmbeddedWeb.java` beside the `lib` directory:

```java
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.zooglass.embedded.EmbeddedOptions;
import io.zooglass.embedded.EmbeddedRuntime;
import io.zooglass.embedded.RuntimeUnavailableException;
import io.zooglass.embedded.SnapshotProjectionException;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

public class EmbeddedWeb {
    private static final String CONFIG = """
        {"contractVersion":2,"storage":"memory","maxStreams":16,
         "identityWindow":32,"maxHistoryEntries":8,
         "sources":[{"id":"orders","epoch":"example-1"}],
         "views":[{"id":"summary","fields":{
           "order":{"sourceId":"orders","type":"order","mode":"latestBySequence"}}}]}
        """;
    private static final String PAGE = """
        <!doctype html><html lang="en"><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>Embedded order snapshot</title>
        <h1>Order order-42</h1><button id="refresh">Read snapshot</button>
        <p id="status" role="status">No snapshot requested</p><pre id="view"></pre>
        <script>
        const button = document.querySelector('#refresh');
        button.onclick = async () => {
          button.disabled = true;
          document.querySelector('#view').textContent = '';
          document.querySelector('#status').textContent = 'Reading';
          try {
            const response = await fetch('/snapshot', {cache:'no-store', signal:AbortSignal.timeout(3000)});
            if (!response.ok) throw new Error('Snapshot unavailable');
            const snapshot = await response.json();
            document.querySelector('#view').textContent = JSON.stringify(snapshot, null, 2);
            document.querySelector('#status').textContent = 'Snapshot retrieved';
          } catch {
            document.querySelector('#status').textContent = 'Unavailable; try again when the application is ready';
          } finally { button.disabled = false; }
        };
        </script></html>
        """;

    public static void main(String[] args) throws Exception {
        if (args.length > 1) throw new IllegalArgumentException("Use zero args or one port");
        int port = args.length == 0 ? 8081 : Integer.parseInt(args[0]);
        try (var runtime = EmbeddedRuntime.open(CONFIG, EmbeddedOptions.memory(1));
             var deadlines = Executors.newSingleThreadScheduledExecutor()) {
            var receipt = runtime.publish("""
                {"sourceId":"orders","epoch":"example-1","sourceEntityId":"order-42",
                 "publicationSequence":1,"type":"order","payload":{"state":"placed"}}
                """);
            if (!receipt.status().equals("applied")) throw new IllegalStateException("Demo input refused");
            var server = HttpServer.create(new InetSocketAddress("127.0.0.1", port), 8);
            try {
                server.createContext("/", exchange -> {
                    var deadline = deadlines.schedule(exchange::close, 5, TimeUnit.SECONDS);
                    try (exchange) {
                        if (!exchange.getRequestMethod().equals("GET")) {
                            exchange.getResponseHeaders().set("Allow", "GET");
                            respond(exchange, 405, "text/plain", "Use GET");
                        } else if (exchange.getRequestURI().getRawPath().equals("/")) {
                            respond(exchange, 200, "text/html", PAGE);
                        } else if (exchange.getRequestURI().getRawPath().equals("/snapshot")) {
                            try {
                                var snapshot = runtime.snapshot("summary", "order-42");
                                respond(exchange, snapshot.isPresent() ? 200 : 404, "application/json",
                                        snapshot.map(value -> value.json()).orElse("{}"));
                            } catch (RuntimeUnavailableException | SnapshotProjectionException failure) {
                                respond(exchange, 503, "text/plain", "Snapshot unavailable");
                            }
                        } else {
                            respond(exchange, 404, "text/plain", "Not found");
                        }
                    } finally { deadline.cancel(false); }
                });
                server.start();
                System.out.println("Open http://127.0.0.1:" + server.getAddress().getPort()
                        + "/ then press Enter here to stop.");
                System.in.read();
            } finally { server.stop(0); }
        }
    }

    private static void respond(HttpExchange exchange, int status, String type, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", type + "; charset=utf-8");
        exchange.getResponseHeaders().set("Cache-Control", "no-store");
        exchange.getResponseHeaders().set("X-Content-Type-Options", "nosniff");
        exchange.sendResponseHeaders(status, bytes.length);
        exchange.getResponseBody().write(bytes);
    }
}
```

Run it in an interactive terminal:

```sh
java --add-modules jdk.httpserver --class-path "lib/*" EmbeddedWeb.java
```

If port 8081 is already in use, append a different port to the Java command, for
example `EmbeddedWeb.java 18086`, and use that port in the URL.

Open `http://127.0.0.1:8081/` and press Read snapshot. The result should contain
`data.order.state: "placed"`. You can also request `/snapshot` directly with `curl`.
Press Enter in the application terminal to stop the HTTP server before closing the
runtime. The example seeds one publication; it does not generate continuing input.
In your application, the event handler supplies subsequent publications.

The default JDK server dispatches requests serially. A five-second task closes an
active exchange; that is cleanup protection, not a hard deadline for runtime work
or a production HTTP admission policy. The browser has its own three-second wait.
Use your framework's bounded admission, request deadlines and connection management
for deployment. Do not replace the handler with an unbounded task queue.

## Integrate with an existing endpoint

Authenticate and authorise the requested view/entity before calling ZooGlass. Keep
opaque IDs as data, validate the request and map an unknown view to your chosen
not-found response. A known but waiting view is still a valid snapshot. Map runtime
unavailability to a controlled response without returning raw exceptions.

The example sends complete snapshot JSON with `no-store` and renders it through
`textContent`. It does not insert payload values into HTML. If you cache responses,
define the access, freshness and invalidation policy explicitly rather than relying
on a browser or proxy default.

For ongoing updates, use the [pull subscription API](subscriptions.md) behind an
application-owned streaming endpoint. Give each reader a bounded network queue and
close its subscription when the connection ends. Enforce access renewal/revocation
in that endpoint. The existing service's [browser contract](../service/browser.md)
is an alternative when you want those transport responsibilities supplied by ZooGlass.
