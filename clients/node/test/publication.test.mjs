import test from "node:test";
import assert from "node:assert/strict";
import { preparePublication, assessRequiredTargets } from "../dist/index.js";
import { parseReceipt } from "../dist/receipt.js";
const event = {
  sourceId: "feed",
  epoch: "run",
  sourceEntityId: "item",
  publicationSequence: 1,
  type: "reading",
  payload: { value: 10 },
};
const wire = JSON.stringify(event);
const p = preparePublication(wire);
const accepted = {
  viewId: "view",
  entityId: "item",
  status: "accepted",
  reason: null,
  changedFields: [],
  fields: [
    { field: "value", status: "accepted", reason: null, changed: false },
  ],
};
const outcome = (patch = {}) =>
  JSON.stringify({
    status: "committed",
    reason: "sqlite",
    stream: { sourceId: "feed", epoch: "run", sourceEntityId: "item" },
    publicationSequence: 1,
    version: 1,
    changedViews: [],
    targets: [accepted],
    ...patch,
  });
const read = (raw) => parseReceipt(raw, p.identity, 1024 * 1024);
const required = [{ viewId: "view", entityId: "item", field: "value" }];

test("preparation retains exact bytes and immutable identity, including escaped envelope keys", () => {
  const raw =
    ' {"sourceId":"feed","epoch":"run","sourceEntityId":"item","publication\\u0053equence":9007199254740991,"type":"reading","payload":{"publicationSequence":1.0,"value":9007199254740993}} ';
  const prepared = preparePublication(raw);
  assert.equal(prepared.bytes, raw);
  assert.equal(prepared.identity.publicationSequence, 9007199254740991);
  assert.ok(Object.isFrozen(prepared));
  assert.ok(Object.isFrozen(prepared.identity));
});
for (const token of ["1.0", "1e0", "0", "-1", "9007199254740992", '"1"'])
  test(`reject sequence token ${token}`, () => {
    assert.throws(() =>
      preparePublication(
        wire.replace(
          '"publicationSequence":1',
          `"publicationSequence":${token}`,
        ),
      ),
    );
  });
test("preparation rejects extra commands, duplicate keys and both byte-budget violations", () => {
  for (const extra of [{ fact: {} }, { throughSequence: 1 }, { other: true }])
    assert.throws(() =>
      preparePublication(JSON.stringify({ ...event, ...extra })),
    );
  assert.throws(() =>
    preparePublication(
      wire.replace('"epoch":"run"', '"epoch":"run","ep\\u006fch":"run"'),
    ),
  );
  assert.throws(() => preparePublication(wire, { maxPublicationBytes: 10 }));
  assert.throws(() =>
    preparePublication(wire.replace('"value":10', '"value":1e100'), {
      maxPublicationBytes: 180,
    }),
  );
  assert.throws(() =>
    preparePublication(wire.replace('"value":10', '"value":"\\ud800"')),
  );
});
test("identity blank rules match Java rather than JavaScript trimming", () => {
  for (const id of ["\u00a0", "\ufeff", "\u0085"])
    assert.equal(
      preparePublication(JSON.stringify({ ...event, sourceId: id })).identity
        .sourceId,
      id,
    );
  for (const id of ["", " ", "\u001c", "\u2003"])
    assert.throws(() =>
      preparePublication(JSON.stringify({ ...event, sourceId: id })),
    );
});
test("receipts preserve exact long versions and distinguish admission from target acceptance", () => {
  const receipt = read(
    outcome().replace('"version":1', '"version":9223372036854775807'),
  );
  assert.equal(receipt.version, "9223372036854775807");
  assert.equal(receipt.durable, true);
  assert.equal(assessRequiredTargets(receipt, required).status, "passed");
  const rejected = {
    ...accepted,
    status: "rejected",
    reason: "factMetadataRequired",
    fields: [
      {
        field: "value",
        status: "rejected",
        reason: "factMetadataRequired",
        changed: false,
      },
    ],
  };
  const held = read(outcome({ targets: [rejected] }));
  assert.equal(held.durable, true);
  assert.equal(assessRequiredTargets(held, required).status, "failed");
  assert.equal(
    read(outcome({ status: "applied", reason: "memory" })).durable,
    false,
  );
  assert.equal(
    read(outcome({ status: "duplicate", reason: "alreadyApplied" })).durable,
    false,
  );
});
test("version zero is valid rejection evidence; failed processing has no version", () => {
  assert.equal(
    read(
      outcome({
        status: "rejected",
        reason: "unknownSource",
        version: 0,
        targets: [],
      }),
    ).version,
    "0",
  );
  assert.equal(
    read(
      outcome({
        status: "failed",
        reason: "processingFailure",
        version: null,
        targets: [],
      }),
    ).version,
    null,
  );
});
test("legacy missing/null targets and fields are unknown, never acceptance", () => {
  for (const targets of [
    null,
    undefined,
    [{ ...accepted, fields: null }],
    [{ ...accepted, fields: undefined }],
  ]) {
    const r = read(
      outcome({ status: "duplicate", reason: "alreadyCommitted", targets }),
    );
    assert.equal(assessRequiredTargets(r, required).status, "unknown");
    assert.throws(() => read(outcome({ targets })));
  }
  assert.throws(() => assessRequiredTargets(read(outcome()), []));
  assert.equal(
    assessRequiredTargets(read(outcome()), [{ ...required[0], field: "other" }])
      .status,
    "unknown",
  );
});
test("unmapped targets fail required policy and changed fields are not inferred from accepted fields", () => {
  const unmapped = {
    viewId: "view",
    entityId: null,
    status: "rejected",
    reason: "unknownEntityMapping",
    changedFields: [],
    fields: [],
  };
  assert.equal(
    assessRequiredTargets(read(outcome({ targets: [unmapped] })), required)
      .status,
    "failed",
  );
  assert.deepEqual(
    read(
      outcome({
        targets: [
          {
            ...accepted,
            changedFields: ["other", "value"],
            fields: [{ ...accepted.fields[0], changed: true }],
          },
        ],
      }),
    ).targets[0].changedFields,
    ["other", "value"],
  );
});
test("strict receipt schema rejects mismatches, unknown pairs, duplicates and malformed numbers", () => {
  for (const patch of [
    { status: "committed", reason: "memory" },
    { status: "mystery" },
    { publicationSequence: 2 },
    { version: null },
    { version: -1 },
    { targets: [accepted, accepted] },
    {
      targets: [
        { ...accepted, fields: [accepted.fields[0], accepted.fields[0]] },
      ],
    },
    { stream: null },
    {
      targets: [{ ...accepted, status: "rejected", reason: "behindWatermark" }],
    },
    { extra: true },
  ])
    assert.throws(() => read(outcome(patch)), JSON.stringify(patch));
  for (const token of ["1.0", "1e0", "9223372036854775808"])
    assert.throws(() =>
      read(outcome().replace('"version":1', `"version":${token}`)),
    );
  assert.throws(() =>
    read(
      outcome({
        status: "duplicate",
        reason: "alreadyCommitted",
        changedViews: ["view"],
      }),
    ),
  );
});

test("inconsistent visibility evidence is rejected; mixed required-contribution release is valid", () => {
  for (const t of [
    { ...accepted, fields: [{ ...accepted.fields[0], changed: true }] },
    { ...accepted, changedFields: ["value"] },
    {
      ...accepted,
      status: "rejected",
      reason: "behindWatermark",
      changedFields: ["value"],
      fields: [
        {
          field: "value",
          status: "rejected",
          reason: "behindWatermark",
          changed: true,
        },
      ],
    },
    {
      ...accepted,
      status: "rejected",
      reason: "behindWatermark",
      fields: null,
    },
  ])
    assert.throws(() =>
      read(
        outcome({
          status: "duplicate",
          reason: "alreadyCommitted",
          targets: [t],
        }),
      ),
    );
  const mixed = {
    ...accepted,
    changedFields: ["value", "late", "earlier"],
    fields: [
      { ...accepted.fields[0], changed: true },
      {
        field: "late",
        status: "rejected",
        reason: "behindWatermark",
        changed: true,
      },
    ],
  };
  assert.equal(
    read(outcome({ targets: [mixed] })).targets[0].fields[1].changed,
    true,
  );
});
