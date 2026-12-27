import assert from "node:assert/strict";
import test from "node:test";
import {
  availabilityActions,
  availabilityRequest,
  canReopen,
  normalizeReason,
  REOPEN_WARNING,
  reopenRequest,
  RETURN_NOTE,
  returnRequest,
} from "../src/lib/listingLifecycle.ts";

test("only admins see Reopen for edits, and only on approved listings", () => {
  assert.equal(canReopen("admin", { status: "approved" }), true);
  for (const status of ["draft", "submitted", "archived"]) {
    assert.equal(canReopen("admin", { status }), false);
  }
  assert.equal(canReopen("agent", { status: "approved" }), false);
});

test("the request carries the listing version and a cleaned reason", () => {
  const { path, init } = reopenRequest({ id: "a b/c", version: 7 }, "  Add   new photos\n and walkthrough ");
  assert.equal(path, "/staff/properties/a%20b%2Fc/reopen");
  assert.equal(init.method, "POST");
  assert.deepEqual(JSON.parse(init.body), { version: 7, reason: "Add new photos and walkthrough" });
});

test("empty, too short or too long reasons are refused before any request", () => {
  for (const reason of ["", "   ", "ab", " a \n "]) {
    assert.throws(() => reopenRequest({ id: "x", version: 1 }, reason), /reason/);
  }
  assert.throws(() => reopenRequest({ id: "x", version: 1 }, "x".repeat(501)), /500/);
  assert.equal(normalizeReason("x".repeat(500)).length, 500);
});

test("the confirmation explains the temporary public removal and what is kept", () => {
  for (const words of ["customer search", "AI recommendations", "website", "approves it again", "enquiries"]) {
    assert.ok(REOPEN_WARNING.includes(words), words);
  }
});

test("only admins get availability actions, on approved listings and drafts", () => {
  const listed = { status: "approved", availability: "available" };
  assert.deepEqual(availabilityActions("admin", listed).map((a) => a.target), ["sold", "withdrawn"]);
  assert.deepEqual(availabilityActions("admin", { ...listed, availability: "sold" }).map((a) => a.target), ["available"]);
  assert.deepEqual(availabilityActions("admin", { status: "draft", availability: "withdrawn" }).map((a) => a.label),
    ["Relist as available"]);
  assert.deepEqual(availabilityActions("agent", listed), []);
  assert.deepEqual(availabilityActions("admin", { ...listed, status: "submitted" }), []);
  for (const action of availabilityActions("admin", listed)) {
    assert.ok(action.warning.includes("customer search") && action.warning.includes("kept"), action.label);
  }
});

test("availability requests carry version, target and a cleaned reason", () => {
  const { path, init } = availabilityRequest({ id: "p 1", version: 4 }, "sold", "  Owner  sold it ");
  assert.equal(path, "/staff/properties/p%201/availability");
  assert.deepEqual(JSON.parse(init.body), { version: 4, availability: "sold", reason: "Owner sold it" });
  assert.throws(() => availabilityRequest({ id: "x", version: 1 }, "available", " "), /reason/);
});

test("returning a submitted listing sends its version and a required, cleaned reason", () => {
  const { path, init } = returnRequest({ id: "a b/c", version: 4 }, "  Price does   not match ");
  assert.equal(path, "/staff/properties/a%20b%2Fc/return-to-draft");
  assert.equal(init.method, "POST");
  assert.deepEqual(JSON.parse(init.body), { version: 4, reason: "Price does not match" });
  for (const reason of ["", "  ", "ab"]) assert.throws(() => returnRequest({ id: "x", version: 1 }, reason), /reason/);
  assert.throws(() => returnRequest({ id: "x", version: 1 }, "x".repeat(501)), /500/);
  assert.match(RETURN_NOTE, /agent .* sees your reason/);
});
