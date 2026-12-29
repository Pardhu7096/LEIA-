import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const code = ts.transpileModule(readFileSync(new URL("../src/lib/nearby-places.ts", import.meta.url), "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const exports = {};
runInNewContext(code, { exports, URL });
const { nearbyUrl, parseNearby } = exports;
const id = "00000000-0000-4000-8000-000000000001";
const place = { id: "test", name: "Synthetic school", address: "Synthetic address",
  directions_url: "https://www.google.com/maps/dir/?api=1&destination=School&destination_place_id=test",
  attributions: [{ provider: "Example" }] };

test("builds a public category URL without exposing a pin", () => {
  assert.equal(String(nearbyUrl("https://api.example.test", id, "schools")),
    "https://api.example.test/properties/" + id + "/nearby-public?category=schools");
});
test("rejects invalid origin, property and category", () => {
  assert.throws(() => nearbyUrl("http://api.example.test", id, "schools"));
  assert.throws(() => nearbyUrl("https://api.example.test", "../secret", "schools"));
  assert.throws(() => nearbyUrl("https://api.example.test", id, "invalid"));
});
test("validates places and allows approved destination link", () => {
  const result = parseNearby({ status: "ready", places: [place] });
  assert.equal(result.places[0].directionsUrl, place.directions_url);
  assert.equal(result.places[0].attributions[0], "Example");
});
test("rejects malicious destinations and private origin parameters", () => {
  for (const url of ["https://evil.test/maps/dir/?api=1", place.directions_url + "&origin=private"]) {
    assert.equal(parseNearby({status: "ready", places: [{...place, directions_url: url}]}).places[0].directionsUrl, null);
  }
});
test("handles missing location and rejects malformed or oversized responses", () => {
  assert.equal(parseNearby({status: "missing_pin", places: []}).status, "missing_pin");
  assert.throws(() => parseNearby({status: "missing_pin", places: [place]}));
  assert.throws(() => parseNearby({status: "ready", places: Array(6).fill(place)}));
  assert.throws(() => parseNearby({status: "ready", places: [{...place, name: ""}]}));
});
