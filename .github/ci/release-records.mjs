import { lstatSync, readFileSync } from "node:fs";

// Only versioned evidence indexes qualify. Runtime/configuration JSON stays conservative.
export function isReleaseRecord(path) {
  return /^zooglass\/embedded\/releases\/(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.json$/.test(
    path,
  );
}

const hash = /^[a-f0-9]{64}$/;
const commit = /^[a-f0-9]{40}$/;
const requiredAssets = [
  "bundle.zip",
  "manifest.json",
  "candidate.json",
  "compatibility.json",
  "compatibility-baseline.tar.gz",
  "reproducibility.json",
  "public-key.asc",
  "release-notes.md",
  "public-consumer-report.json",
  "public-preparation-manifest.json",
  "public-preparation-reference.json",
];

function object(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function keys(value, required, optional = []) {
  return (
    object(value) &&
    required.every((key) => Object.hasOwn(value, key)) &&
    Object.keys(value).every(
      (key) => required.includes(key) || optional.includes(key),
    )
  );
}

export function releaseRecordErrors(path, record) {
  const errors = [];
  const check = (condition, message) => {
    if (!condition) errors.push(`${path}: ${message}`);
  };
  check(
    isReleaseRecord(path),
    "expected a versioned embedded release index path",
  );
  if (!isReleaseRecord(path)) return errors;
  const version = path.slice(path.lastIndexOf("/") + 1, -5);
  const fields = [
    "format",
    "coordinates",
    "sourceCommit",
    "publicationDate",
    "deploymentId",
    "primaryFingerprint",
    "assets",
  ];
  check(
    keys(record, fields, ["baselineManifestSha256"]),
    "invalid index fields",
  );
  if (!object(record)) return errors;
  check(record.format === 1, "unsupported index format");
  check(
    record.coordinates === `io.zooglass:zooglass-embedded:${version}`,
    "coordinates must match filename",
  );
  check(
    typeof record.sourceCommit === "string" && commit.test(record.sourceCommit),
    "invalid source commit",
  );
  const date = record.publicationDate;
  check(
    typeof date === "string" &&
      /^\d{4}-\d{2}-\d{2}$/.test(date) &&
      Number.isFinite(Date.parse(date)) &&
      new Date(date).toISOString().slice(0, 10) === date,
    "invalid publication date",
  );
  check(
    typeof record.deploymentId === "string" &&
      /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(record.deploymentId),
    "invalid deployment ID",
  );
  check(
    typeof record.primaryFingerprint === "string" &&
      /^[A-F0-9]{40}$/.test(record.primaryFingerprint),
    "invalid signing fingerprint",
  );
  if (Object.hasOwn(record, "baselineManifestSha256"))
    check(
      typeof record.baselineManifestSha256 === "string" &&
        hash.test(record.baselineManifestSha256),
      "invalid baseline manifest hash",
    );
  check(object(record.assets), "assets must be an object");
  if (!object(record.assets)) return errors;
  for (const name of requiredAssets)
    check(Object.hasOwn(record.assets, name), `missing asset ${name}`);
  for (const [name, asset] of Object.entries(record.assets)) {
    check(
      /^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(name),
      `invalid asset name ${name}`,
    );
    check(keys(asset, ["sha256", "url"]), `invalid fields for asset ${name}`);
    if (!object(asset)) continue;
    check(
      typeof asset.sha256 === "string" && hash.test(asset.sha256),
      `invalid SHA-256 for ${name}`,
    );
    check(
      asset.url ===
        `https://github.com/sproates/zooglass/releases/download/embedded-v${version}/${name}`,
      `incorrect release URL for ${name}`,
    );
  }
  return errors;
}

export function checkReleaseRecords(paths) {
  const errors = [];
  for (const path of paths.filter(isReleaseRecord)) {
    try {
      const stat = lstatSync(path);
      if (!stat.isFile() || stat.size > 256 * 1024)
        throw new Error("expected a regular index file of at most 256 KiB");
      errors.push(
        ...releaseRecordErrors(path, JSON.parse(readFileSync(path, "utf8"))),
      );
    } catch (error) {
      // Deleted paths remain in the diff; removal is reviewed, not a runtime change.
      if (error.code !== "ENOENT") errors.push(`${path}: ${error.message}`);
    }
  }
  if (errors.length) throw new Error(errors.join("\n"));
}
