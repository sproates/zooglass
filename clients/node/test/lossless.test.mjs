import assert from "node:assert/strict";
import test from "node:test";
import { Decimal, parseJson, canonicalJson } from "../dist/lossless.js";

test("exact decimal values and canonical key ordering survive the package boundary", () => {
  const value = parseJson('{"z":9007199254740993,"a":1.2300}');
  assert.ok(value.z instanceof Decimal);
  assert.equal(value.z.text, "9007199254740993");
  assert.equal(
    canonicalJson('{"z":9007199254740993,"a":1.2300}'),
    '{"a":1.23,"z":9007199254740993}',
  );
});

test("escaped duplicate keys, malformed Unicode and trailing data fail closed", () => {
  for (const input of ['{"a":1,"\\u0061":2}', '"\\ud800"', "{} true"]) {
    assert.throws(() => parseJson(input));
  }
});

test("expanded canonical values and nested containers remain bounded", () => {
  assert.throws(() => parseJson("1e100", 100));
  assert.throws(() => parseJson("[".repeat(65) + "0" + "]".repeat(65)));
  assert.equal(canonicalJson("1e2", 3), "100");
});
