import assert from "node:assert/strict";
import { createHash, createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import { isIP } from "node:net";
import test from "node:test";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const secret = "test-only-relay-key-never-a-real-credential";
const propertyId = "01234567-89ab-cdef-0123-456789abcdef";
const body = '{"request_id":"synthetic"}';
const source = readFileSync(new URL("../src/lib/enquiry-relay.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
});

function signer(env, requestHeaders) {
  const exports = {};
  runInNewContext(outputText, {
    exports, Buffer, URL,
    process: { env: { LEIA_ENQUIRY_RELAY_SECRET: secret, ...env } },
    require(name) {
      if (name === "server-only") return {};
      if (name === "node:crypto") return { createHash, createHmac };
      if (name === "node:net") return { isIP };
      assert.equal(name, "next/headers");
      return { headers: async () => new Headers(requestHeaders) };
    },
  });
  return exports.signEnquiry;
}

test("direct Vercel sources use platform addresses and sign the body and property", async () => {
  const one = await signer({ VERCEL: "1" }, {
    "x-vercel-forwarded-for": "192.0.2.1", "x-forwarded-for": "203.0.113.10",
  })(propertyId, body);
  const two = await signer({ VERCEL: "1" }, {
    "x-vercel-forwarded-for": "192.0.2.2", "x-forwarded-for": "203.0.113.10",
  })(propertyId, body);
  const [version, timestamp, first, signature] = one.split(".");
  assert.equal(version, "v1");
  assert.notEqual(first, two.split(".")[2]);
  assert.equal(first, createHmac("sha256", secret).update("source:192.0.2.1").digest("hex"));
  const digest = createHash("sha256").update(body).digest("hex");
  const expected = createHmac("sha256", secret).update(`v1.${timestamp}.${first}.${propertyId}.${digest}`).digest("hex");
  assert.equal(signature, expected);
  assert(!one.includes("192.0.2.1"));
});

test("IPv4-mapped IPv6 and its IPv4 address share one quota", async () => {
  const getSource = async (address) => {
    const token = await signer({ VERCEL: "1" }, {
      "x-vercel-forwarded-for": address,
    })(propertyId, body);
    return token.split(".")[2];
  };
  assert.equal(await getSource("192.0.2.1"), await getSource("::ffff:192.0.2.1"));
  assert.equal(await getSource("2001:0db8:0000:0000:0000:0000:0000:1"), await getSource("2001:db8::1"));
});

test("unsupported ingress, missing managed address, and short keys fail closed", async () => {
  await assert.rejects(signer({}, {
    "host": "example.com", "x-forwarded-for": "192.0.2.1", "x-vercel-forwarded-for": "192.0.2.1",
  })(propertyId, body), /trusted enquiry ingress/);
  await assert.rejects(signer({ VERCEL: "1" }, {
    "x-vercel-forwarded-for": "192.0.2.1, 192.0.2.2",
  })(propertyId, body), /verified enquiry source/);
  await assert.rejects(signer({ VERCEL: "1" }, {
    "x-forwarded-for": "192.0.2.1",
  })(propertyId, body), /verified enquiry source/);
  await assert.rejects(signer({ VERCEL: "1", LEIA_ENQUIRY_RELAY_SECRET: "short" }, {})(propertyId, body), /not configured/);
});

test("the Caddy ingress mode uses only the proxy-set client address", async () => {
  const caddy = { LEIA_ENQUIRY_INGRESS: "caddy" };
  const token = await signer(caddy, {
    "x-leia-client-ip": "192.0.2.7", "x-forwarded-for": "203.0.113.10", "x-vercel-forwarded-for": "203.0.113.11",
  })(propertyId, body);
  assert.equal(token.split(".")[2], createHmac("sha256", secret).update("source:192.0.2.7").digest("hex"));
  await assert.rejects(signer(caddy, { "x-forwarded-for": "192.0.2.1" })(propertyId, body), /verified enquiry source/);
  await assert.rejects(signer(caddy, { "x-leia-client-ip": "192.0.2.1, 192.0.2.2" })(propertyId, body), /verified enquiry source/);
  await assert.rejects(signer({ LEIA_ENQUIRY_INGRESS: "other" }, {
    host: "example.com", "x-leia-client-ip": "192.0.2.1",
  })(propertyId, body), /trusted enquiry ingress/);
});

test("the explicit preview mode is limited to loopback web and API origins", async () => {
  const local = { LEIA_ENQUIRY_LOCAL_PREVIEW: "1", LEIA_API_ORIGIN: "http://127.0.0.1:8000" };
  assert.match(await signer(local, { host: "127.0.0.1:3000" })(propertyId, body), /^v1\./);
  await assert.rejects(signer(local, { host: "example.com" })(propertyId, body), /trusted enquiry ingress/);
  await assert.rejects(signer({ ...local, LEIA_API_ORIGIN: "https://example.com" }, {
    host: "127.0.0.1:3000",
  })(propertyId, body), /trusted enquiry ingress/);
});
