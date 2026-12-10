import { caseDeadline } from "../../../src/ha-cases/runner-support.js";
import { LostReceipt } from "../../../src/ha-cases/wire.js";
import { Episode } from "../../../src/service/ha/recovery.js";
import type { NodeTransport } from "../../../src/service/ha/transport.js";
import { wire, receipt } from "../../helpers/ha.js";

async function main() {
  const caseExpiry = process.argv[2] === "case-expiry";
  const deadline = caseDeadline(
    new AbortController().signal,
    caseExpiry ? 40 : 30000,
  );
  try {
    const gate = new LostReceipt({
      connect: async () => ({
        next: async () => wire("receipt", receipt()),
        close() {},
        send() {},
      }),
    } as unknown as NodeTransport);
    const episode = new Episode({
      stepMillis: caseExpiry ? 1000 : 40,
      episodeMillis: 2000,
    });
    const channel = await gate.connect(
      "https://fixture.test",
      "/events",
      deadline.signal,
    );
    const held = channel.next(episode.signal(deadline.signal));
    await gate.observed.promise;
    process.stdout.write("receipt-withheld\n");
    try {
      await held;
      throw new Error("Withheld receipt unexpectedly delivered");
    } catch (error) {
      if (!(error instanceof Error) || error.name !== "TimeoutError")
        throw error;
      if (deadline.signal.aborted !== caseExpiry)
        throw new Error("Wrong deadline fired", { cause: error });
      process.stdout.write(
        caseExpiry ? "case-deadline-expired\n" : "receipt-step-expired\n",
      );
    }
  } finally {
    deadline.close();
    process.stdout.write("cleanup-and-report-complete\n");
  }
}
main().catch((error) => {
  process.stderr.write(String(error));
  process.exitCode = 1;
});
