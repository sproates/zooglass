import { existsSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";

// A small stand-in for the Java service process, used only by ownership tests.
const mode = process.argv[2];
const database = process.argv
  .find((arg) => arg.startsWith("--zooglass.database="))
  ?.slice("--zooglass.database=".length);
if (mode === "database-exit" && database && !existsSync(database)) {
  writeFileSync(database, "created before failed startup");
}
writeFileSync(
  new URL("started.json", import.meta.url),
  JSON.stringify({
    pid: process.pid,
    requestedPort: Number(
      process.argv
        .find((arg) => arg.startsWith("--server.port="))
        ?.split("=")[1],
    ),
    config: process.env.ZOOGLASS_CONFIG,
    database,
    databaseExists: database !== undefined && existsSync(database),
  }),
);
if (mode === "exit" || mode === "database-exit") {
  process.kill(process.pid, "SIGTERM");
}
if (mode === "stubborn") {
  process.on("SIGTERM", () => {});
}
if (mode.startsWith("term-")) {
  process.on("SIGTERM", () => {
    process.exit(Number(mode.slice("term-".length)));
  });
}

const argument = process.argv.find((arg) => arg.includes("--server.port="));
const port = Number(argument.match(/--server.port=(\d+)/)[1]);
const server = createServer((_request, response) => {
  response.statusCode = mode === "unhealthy" ? 503 : 200;
  response.end("{}");
});
server.listen(port, "127.0.0.1", () => {
  const file = process.argv
    .find((arg) => arg.startsWith("-DPORTFILE="))
    .slice("-DPORTFILE=".length);
  writeFileSync(file, String(server.address().port));
});

const protectedSettings = JSON.parse(
  process.env.SPRING_APPLICATION_JSON ?? "{}",
);
if (protectedSettings["zooglass.access.operator-port"] !== undefined) {
  const operator = createServer((request, response) => {
    response.statusCode =
      request.headers.authorization ===
      `Bearer ${protectedSettings["zooglass.access.operator-token"]}`
        ? 200
        : 401;
    response.end("{}");
  });
  operator.listen(
    protectedSettings["zooglass.access.operator-port"],
    "127.0.0.1",
    () => {
      const line = `Tomcat started on ports ${server.address().port} (https), ${operator.address().port} (http) with context path '/'\n`;
      process.stdout.write(line.slice(0, 31));
      setTimeout(() => process.stdout.write(line.slice(31)), 10);
    },
  );
}
