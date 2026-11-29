import { startCalibrationFixture } from "./calibration-server.js";
import { shapes, type Shape } from "./workload.js";
const shape = process.argv[2] as Shape;
if (!shapes.includes(shape) || !process.send)
  throw new Error("Invalid calibration child launch");
// Parent loss during listener startup is a shutdown request too.
const starting = startCalibrationFixture(shape);
let closing: Promise<void> | undefined;
function close() {
  closing ??= starting.then(async (fixture) => {
    try {
      await fixture.close();
    } finally {
      if (process.connected) process.disconnect?.();
    }
  });
  return closing;
}
function stop() {
  void close().catch((error) => {
    process.exitCode = 1;
    process.stderr.write(String(error) + "\n");
  });
}
process.on("message", (message) => {
  if (message === "close") stop();
});
process.once("disconnect", stop);
process.once("SIGTERM", stop);
const fixture = await starting;
if (!process.connected || closing) {
  await close();
} else {
  process.send(
    { type: "ready", baseUrl: fixture.baseUrl },
    (error: Error | null) => {
      if (error) stop();
    },
  );
}
