import assert from "node:assert/strict";
import { parseRecords } from "../src/features/enquiries/importRecords.js";

assert.deepEqual(parseRecords('[{"a":1},{"b":2}]'), [{ a: 1 }, { b: 2 }]);
assert.deepEqual(parseRecords('{"records":[{"a":1}]}'), [{ a: 1 }]);
assert.deepEqual(parseRecords('{"phone":"98450 11223"}'), [{ phone: "98450 11223" }]);
assert.throws(() => parseRecords("not json"), /not valid JSON/);
assert.throws(() => parseRecords("[]"), /list of lead records/);
assert.throws(() => parseRecords("[1,2]"), /list of lead records/);
assert.throws(() => parseRecords("null"), /list of lead records/);
assert.throws(() => parseRecords(JSON.stringify(Array(201).fill({ a: 1 }))), /at most 200/);
console.log("intakev3 import parsing ok");
