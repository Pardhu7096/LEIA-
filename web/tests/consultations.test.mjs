import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const source = readFileSync(new URL("../src/lib/consultations.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
});

function load(env) {
  const exports = {};
  runInNewContext(outputText, { exports, Buffer, process: { env }, require: () => ({}) });
  return exports;
}

test("consultations stay held without the flag and a long relay secret", () => {
  assert.equal(load({}).publicConsultationsEnabled(), false);
  assert.equal(load({ LEIA_PUBLIC_CONSULTATIONS_ENABLED: "true", LEIA_ENQUIRY_RELAY_SECRET: "short" }).publicConsultationsEnabled(), false);
  assert.equal(load({ LEIA_PUBLIC_CONSULTATIONS_ENABLED: "true", LEIA_ENQUIRY_RELAY_SECRET: "x".repeat(32) }).publicConsultationsEnabled(), true);
});

test("the public call link accepts only an E.164 number", () => {
  assert.equal(load({}).publicContactPhone(), null);
  assert.equal(load({ LEIA_PUBLIC_CONTACT_PHONE: " +919999900000 " }).publicContactPhone(), "+919999900000");
  for (const bad of ["9999900000", "+0123456789", "+91 99999 00000", "tel:+919999900000", "+91999990000a"]) {
    assert.equal(load({ LEIA_PUBLIC_CONTACT_PHONE: bad }).publicContactPhone(), null, bad);
  }
});
