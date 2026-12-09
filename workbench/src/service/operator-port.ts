/** Discover the additional HTTP connector from the pinned Tomcat startup format.
 * Only used for protected test sessions requesting port 0; never guesses a port.
 */
export class OperatorPortDiscovery {
  private pending = "";
  private discarding = false;
  private candidate?: number;
  private invalid = false;

  get port(): number | undefined {
    return this.invalid ? undefined : this.candidate;
  }

  accept(chunk: string): void {
    for (const character of chunk) {
      if (character === "\n") {
        if (!this.discarding) this.line(this.pending);
        this.pending = "";
        this.discarding = false;
      } else if (!this.discarding) {
        this.pending += character;
        if (this.pending.length > 8192) {
          this.pending = "";
          this.discarding = true;
        }
      }
    }
  }

  private line(line: string): void {
    const match = /Tomcat started on ports (.+) with context path '/.exec(line);
    if (!match) return;
    const connectors = match[1]!.split(", ");
    const https = connectors.filter((value) => /^\d+ \(https\)$/.test(value));
    const http = connectors.filter((value) => /^\d+ \(http\)$/.test(value));
    const port = Number(http[0]?.split(" ")[0]);
    if (
      connectors.length !== 2 ||
      https.length !== 1 ||
      http.length !== 1 ||
      !Number.isInteger(port) ||
      port < 1 ||
      port > 65535 ||
      (this.candidate !== undefined && this.candidate !== port)
    ) {
      this.invalid = true;
    } else {
      this.candidate = port;
    }
  }
}
