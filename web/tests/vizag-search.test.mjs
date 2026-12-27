import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";
const source = readFileSync(new URL("../src/lib/vizag-search.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { vizagSearch } = await import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));

test("applies the Vizag campaign query and a follow-up", () => {
  const f = vizagSearch("Vepagunta lo 50 lakhs lopu 2BHK flats chupinchu");
  assert.deepEqual(f, {location:"Vepagunta", bedrooms:"2",max_price:"5000000",property_type:"flat"});
  assert.deepEqual(vizagSearch("East facing",f), {...f,facing:"east"});
  assert.deepEqual(vizagSearch("Show all properties", f), {});
});
test("Telugu, English and Indian price units", () => {
  assert.deepEqual(vizagSearch("పెందుర్తి లో 2 BHK"), {location:"Pendurthi",bedrooms:"2"});
  assert.deepEqual(vizagSearch("Plots under 1.2 crore"), {max_price:"12000000",property_type:"plot"});
  assert.deepEqual(vizagSearch("Under 50 lakhs"), {max_price:"5000000"});
});
test("does not guess ambiguous questions or rental inventory", () => {
  for(const q of ["hello","Pendurthi or Vepagunta", "between 30 and 40 lakhs", "rent a flat", "50 lakhs to 1 crore"]) assert.equal(vizagSearch(q),null);
});
