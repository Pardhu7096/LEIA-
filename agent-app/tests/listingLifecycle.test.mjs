import assert from "node:assert/strict";
import test from "node:test";
import {
  canReopen,
  normalizeReason,
  REOPEN_WARNING,
  reopenRequest,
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
