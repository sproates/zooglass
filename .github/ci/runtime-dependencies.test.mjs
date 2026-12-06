import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const pom = (name) =>
  readFileSync(
    new URL(`../../zooglass/${name}`, import.meta.url),
    "utf8",
  ).replace(/<!--[\s\S]*?-->/g, "");

test("runtime consumers override Boot JDBC management with the service versions", () => {
  const service = pom("pom.xml");
  for (const artifact of ["postgresql", "sqlite-jdbc"]) {
    const declaration = [
      ...service.matchAll(/<dependency>([\s\S]*?)<\/dependency>/g),
    ]
      .map((match) => match[1])
      .find((block) => block.includes(`<artifactId>${artifact}</artifactId>`));
    assert.ok(declaration, `Missing service dependency ${artifact}`);
    const version = declaration.match(/<version>([^<]+)<\/version>/)?.[1];
    assert.ok(version, `Service must pin ${artifact}`);
    for (const consumer of ["simulation-host", "projection-proof"]) {
      const actual = pom(`${consumer}/pom.xml`).match(
        new RegExp(`<${artifact}\\.version>([^<]+)</${artifact}\\.version>`),
      )?.[1];
      assert.equal(
        actual,
        version,
        `${consumer} must use the service ${artifact} version`,
      );
    }
  }
});
