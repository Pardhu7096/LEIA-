import assert from "node:assert/strict";
import { createHash, timingSafeEqual } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";
import ts from "typescript";

// Test-only values. They are never a real preview credential.
const USER = "preview-tester";
const PASS = "test-only-preview-pass-0000";
const ON = { LEIA_PREVIEW_MODE: "1", LEIA_PREVIEW_USERNAME: USER, LEIA_PREVIEW_PASSWORD: PASS };
const basic = (value) => `Basic ${Buffer.from(value, "utf8").toString("base64")}`;

function load(path, env, requireModule) {
  const source = readFileSync(new URL(path, import.meta.url), "utf8");
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  const exports = {};
  runInNewContext(outputText, { exports, Buffer, URL, process: { env }, require: requireModule });
  return exports;
}

function gate(env) {
  return load("../src/lib/preview-gate.ts", env, (name) => {
    assert.equal(name, "node:crypto");
    return { createHash, timingSafeEqual };
  });
}

class FakeResponse {
  constructor(body = null, init = {}) {
    this.body = body;
    this.status = init.status ?? 200;
    this.headers = new Headers(init.headers);
  }
  static next() {
    const response = new FakeResponse();
    response.passed = true;
    return response;
  }
}

function proxy(env) {
  const { proxy } = load("../src/proxy.ts", env, (name) => {
    if (name === "next/server") return { NextResponse: FakeResponse };
    assert.equal(name, "./lib/preview-gate");
    return gate(env);
  });
  return (path, authorization, method = "GET") => proxy({
    method,
    nextUrl: new URL(path, "https://preview.example.test"),
    headers: new Headers(authorization ? { authorization } : {}),
  });
}

test("mode is off unless enabled, and on only with a usable credential", () => {
  assert.equal(gate({}).previewMode(), "off");
  assert.equal(gate({ LEIA_PREVIEW_MODE: "0" }).previewMode(), "off");
  assert.equal(gate(ON).previewMode(), "on");
});

test("missing, weak or malformed configuration fails closed", () => {
  for (const env of [
    { LEIA_PREVIEW_MODE: "1" },
    { ...ON, LEIA_PREVIEW_USERNAME: "" },
    { ...ON, LEIA_PREVIEW_USERNAME: "a:b" },
    { ...ON, LEIA_PREVIEW_PASSWORD: "short" },
    { ...ON, LEIA_PREVIEW_MODE: "true" },
    { ...ON, LEIA_PREVIEW_MODE: " 1" },
    { RENDER: "true" },
    { RENDER: "true", LEIA_PREVIEW_MODE: "" },
  ]) {
    assert.equal(gate(env).previewMode(), "misconfigured", JSON.stringify(Object.keys(env)));
  }
  assert.equal(gate({ RENDER: "true", LEIA_PREVIEW_MODE: "0" }).previewMode(), "off");
  assert.equal(gate({ RENDER: "true", ...ON }).previewMode(), "on");
});

test("only the exact Basic credential is accepted", () => {
  const { isPreviewAuthorized, previewAllows } = gate(ON);
  assert.equal(isPreviewAuthorized(basic(`${USER}:${PASS}`)), true);
  for (const header of [
    null, "", basic(`${USER}:${PASS}x`), basic(`${USER}x:${PASS}`), basic(`${USER}${PASS}`),
    `Bearer ${PASS}`, `Basic ${USER}:${PASS}`, basic(`${USER}:`),
  ]) {
    assert.equal(isPreviewAuthorized(header), false, String(header));
  }
  assert.equal(previewAllows(basic(`${USER}:${PASS}`)), true);
  assert.equal(previewAllows(null), false);
  assert.equal(gate({}).previewAllows(null), true);
  assert.equal(gate({ LEIA_PREVIEW_MODE: "1" }).previewAllows(basic(`${USER}:${PASS}`)), false);
});

test("passwords containing a colon are compared whole", () => {
  const env = { ...ON, LEIA_PREVIEW_PASSWORD: "test:only:preview:pass" };
  assert.equal(gate(env).isPreviewAuthorized(basic(`${USER}:test:only:preview:pass`)), true);
  assert.equal(gate(env).isPreviewAuthorized(basic(`${USER}:test`)), false);
});

test("proxy gates every path, including listings, assets and Server Function posts", () => {
  const request = proxy(ON);
  for (const [path, method] of [
    ["/", "GET"], ["/properties?location=pendurthi", "GET"],
    ["/properties/2d37e794-7208-402e-a540-60a4d5bb6809", "GET"],
    ["/_next/static/chunks/app.js", "GET"], ["/properties/2d37e794-7208-402e-a540-60a4d5bb6809", "POST"],
  ]) {
    const response = request(path, null, method);
    assert.equal(response.status, 401, path);
    assert.match(response.headers.get("www-authenticate"), /^Basic realm="LEIA private preview"/);
    assert.equal(response.headers.get("x-robots-tag"), "noindex, nofollow, noarchive");
    assert.equal(response.headers.get("cache-control"), "no-store");
    assert.doesNotMatch(String(response.body), new RegExp(PASS));
  }
  const allowed = request("/properties/2d37e794-7208-402e-a540-60a4d5bb6809", basic(`${USER}:${PASS}`));
  assert.equal(allowed.passed, true);
  assert.equal(allowed.headers.get("x-robots-tag"), "noindex, nofollow, noarchive");
  assert.equal(allowed.headers.get("cache-control"), "private, no-store");
});

test("proxy fails closed without a credential and serves a disallow-all robots.txt", () => {
  const response = proxy({ LEIA_PREVIEW_MODE: "1" })("/properties", basic(`${USER}:${PASS}`));
  assert.equal(response.status, 503);
  assert.equal(response.headers.get("www-authenticate"), null);
  const robots = proxy(ON)("/robots.txt", null);
  assert.equal(robots.body, "User-agent: *\nDisallow: /\n");
  assert.equal(robots.headers.get("x-robots-tag"), "noindex, nofollow, noarchive");
});

test("proxy leaves the normal site untouched when preview mode is off", () => {
  const response = proxy({})("/properties/2d37e794-7208-402e-a540-60a4d5bb6809", null);
  assert.equal(response.passed, true);
  assert.equal(response.headers.get("x-robots-tag"), null);
});
