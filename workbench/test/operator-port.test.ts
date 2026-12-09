import assert from "node:assert/strict";
import test from "node:test";
import { OperatorPortDiscovery } from "../src/service/operator-port.js";

const startup = (ports: string) =>
  `INFO o.s.boot.tomcat.TomcatWebServer : Tomcat started on ports ${ports} with context path '/'\n`;

test("operator discovery handles every chunk boundary and ignores initialization", () => {
  const line = startup("12345 (https), 23456 (http)");
  for (let split = 0; split <= line.length; split++) {
    const discovery = new OperatorPortDiscovery();
    discovery.accept("Tomcat initialized with ports 0 (https), 0 (http)\n");
    assert.equal(discovery.port, undefined);
    discovery.accept(line.slice(0, split));
    discovery.accept(line.slice(split));
    assert.equal(discovery.port, 23456);
  }
});

test("operator discovery refuses missing, ambiguous, invalid and conflicting connectors", () => {
  for (const ports of [
    "12345 (https)",
    "12345 (https), 0 (http)",
    "12345 (https), 65536 (http)",
    "12345 (https), 12 (http), 13 (http)",
    "12345 (https), nonsense (http)",
  ]) {
    const discovery = new OperatorPortDiscovery();
    discovery.accept(startup(ports));
    assert.equal(discovery.port, undefined, ports);
  }
  const discovery = new OperatorPortDiscovery();
  discovery.accept(startup("12345 (https), 23456 (http)"));
  discovery.accept(startup("12345 (https), 23457 (http)"));
  assert.equal(discovery.port, undefined);
});

test("operator discovery discards overlong lines without retaining their suffix", () => {
  const discovery = new OperatorPortDiscovery();
  discovery.accept("x".repeat(9000) + startup("12345 (https), 23456 (http)"));
  assert.equal(discovery.port, undefined);
  discovery.accept(startup("12345 (https), 34567 (http)"));
  assert.equal(discovery.port, 34567);
});
