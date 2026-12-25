import "server-only";

import { createHash, createHmac } from "node:crypto";
import { isIP } from "node:net";
import { headers } from "next/headers";

const LOOPBACK = new Set(["localhost", "127.0.0.1", "[::1]"]);

export async function signEnquiry(propertyId: string, body: string) {
  const secret = process.env.LEIA_ENQUIRY_RELAY_SECRET ?? "";
  if (Buffer.byteLength(secret) < 32) throw new Error("Enquiry relay is not configured");

  const incoming = await headers();
  let address: string;
  if (process.env.VERCEL === "1") {
    // Direct Vercel ingress sets this header and strips client-provided forwarding values.
    address = incoming.get("x-vercel-forwarded-for")?.trim() ?? "";
  } else if (process.env.LEIA_ENQUIRY_INGRESS === "caddy") {
    // Lightsail: only Caddy can reach the web container, and its Caddyfile
    // replaces this header with the TCP peer address on every request.
    address = incoming.get("x-leia-client-ip")?.trim() ?? "";
  } else {
    if (process.env.LEIA_ENQUIRY_LOCAL_PREVIEW !== "1") throw new Error("No trusted enquiry ingress");
    const api = new URL(process.env.LEIA_API_ORIGIN ?? "");
    const web = new URL(`http://${incoming.get("host") ?? ""}`);
    if (!LOOPBACK.has(api.hostname) || !LOOPBACK.has(web.hostname)) {
      throw new Error("No trusted enquiry ingress");
    }
    address = "127.0.0.1";
  }

  const family = isIP(address);
  if (!family || address.includes("%")) throw new Error("No verified enquiry source");
  if (family === 6) {
    address = new URL(`http://[${address}]/`).hostname.slice(1, -1);
    if (address.startsWith("::ffff:")) {
      const halves = address.slice(7).split(":").map((half) => Number.parseInt(half, 16));
      address = [halves[0] >> 8, halves[0] & 255, halves[1] >> 8, halves[1] & 255].join(".");
    }
  }

  const source = createHmac("sha256", secret).update(`source:${address}`).digest("hex");
  const timestamp = Math.floor(Date.now() / 1000);
  const digest = createHash("sha256").update(body).digest("hex");
  const prefix = `v1.${timestamp}.${source}`;
  const signature = createHmac("sha256", secret).update(`${prefix}.${propertyId}.${digest}`).digest("hex");

  return `${prefix}.${signature}`;
}
