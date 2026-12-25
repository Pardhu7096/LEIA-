import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const propertyId = "00000000-0000-4000-8000-000000000001";
const media = (suffix, room) => {
  const id = `00000000-0000-4000-8000-00000000000${suffix}`;
  return { id, room, tour: `/property-media/${id}/tour` };
};
const whole = media(2, "Whole Home");
const bedroom = media(3, "Bedroom 2");
const hall = media(4, "Hall");

function compile(file) {
  return ts.transpileModule(readFileSync(new URL(`../src/lib/${file}.ts`, import.meta.url), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
}

const propertiesCode = compile("properties");
const actionCode = compile("property-panorama-action");

function loader(records) {
  const properties = {};
  runInNewContext(propertiesCode, {
    exports: properties, URL, AbortSignal,
    process: { env: { LEIA_API_ORIGIN: "https://api.example.test", LEIA_INTERNAL_API_ORIGIN: "http://api:8000" } },
    require(name) {
      assert.ok(name === "server-only" || name === "./property-filters");
      return {};
    },
    async fetch(url, options) {
      assert.equal(String(url), `http://api:8000/properties/${propertyId}/panoramas?include_whole_home=true`);
      assert.equal(options.cache, "no-store");
      return Response.json(records);
    },
  });
  const action = {};
  runInNewContext(actionCode, {
    exports: action, URL, URLSearchParams,
    require(name) {
      assert.equal(name, "./properties");
      return properties;
    },
  });
  return action.loadPropertyTours;
}

for (const [name, records] of [
  ["Whole Home only", [whole]],
  ["room tours only", [bedroom, hall]],
  ["Whole Home and room tours", [whole, bedroom, hall]],
]) {
  test(`loads ${name} in display order using public viewer URLs`, async () => {
    const result = await loader(records)(propertyId);
    assert.deepEqual(structuredClone(result), records.map(({ id, room, tour }) => ({
      id, room, url: `https://api.example.test${tour}`,
    })));
  });
}

test("rejects a catalogue with a viewer path outside the approved API", async () => {
  const result = await loader([{ ...whole, tour: "//elsewhere.example.test/tour" }])(propertyId);
  assert.equal(result, null);
});
