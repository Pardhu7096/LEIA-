import { createHash, timingSafeEqual } from "node:crypto";

// Private preview gate. The credential lives only in server environment variables.
// Never log the Authorization header or these values.
export const PREVIEW_REALM = "LEIA private preview";
const MIN_PASSWORD_BYTES = 16;

type Env = Record<string, string | undefined>;
export type PreviewMode = "off" | "on" | "misconfigured";

function credential(env: Env) {
  const username = env.LEIA_PREVIEW_USERNAME ?? "";
  const password = env.LEIA_PREVIEW_PASSWORD ?? "";
  if (!username || username.includes(":") || Buffer.byteLength(password) < MIN_PASSWORD_BYTES) return null;
  return `${username}:${password}`;
}

// "on" only with a usable credential. Anything unexpected fails closed.
// Render sets RENDER on its services, so a Render deploy must state the mode explicitly.
export function previewMode(env: Env = process.env): PreviewMode {
  const flag = env.LEIA_PREVIEW_MODE;
  if (flag === "1") return credential(env) ? "on" : "misconfigured";
  if (flag === "0") return "off";
  if (flag === undefined || flag === "") return env.RENDER ? "misconfigured" : "off";
  return "misconfigured";
}

function digest(value: string) {
  return createHash("sha256").update(value, "utf8").digest();
}

export function isPreviewAuthorized(authorization: string | null | undefined, env: Env = process.env) {
  const expected = credential(env);
  if (!expected || !authorization) return false;

  const match = /^Basic ([A-Za-z0-9+/]+={0,2})$/.exec(authorization.trim());
  if (!match) return false;
  const supplied = Buffer.from(match[1], "base64").toString("utf8");
  if (!supplied.includes(":")) return false;

  return timingSafeEqual(digest(supplied), digest(expected));
}

// For server functions: allowed when the gate is off, or on with valid credentials.
export function previewAllows(authorization: string | null | undefined, env: Env = process.env) {
  const mode = previewMode(env);
  return mode === "off" || (mode === "on" && isPreviewAuthorized(authorization, env));
}
