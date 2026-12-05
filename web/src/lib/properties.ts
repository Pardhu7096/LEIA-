import "server-only";

import { facingDirections, propertyQuery, type PropertyFilters, propertyTypes } from "./property-filters";

export type PublicProperty = {
  id: string;
  title: string;
  location: string;
  price: number | null;
  bedrooms: number | null;
  area_sqft: number | null;
  imageUrl: string | null;
  property_type: keyof typeof propertyTypes;
  facing: keyof typeof facingDirections | null;
};

type PropertyResult =
  | { status: "ready"; properties: PublicProperty[] }
  | { status: "unavailable" };

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isNullableNumber(value: unknown): value is number | null {
  return value === null || (typeof value === "number" && Number.isFinite(value));
}

const COVER_PATH = /^\/property-media\/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const LISTINGS_TIMEOUT_MS = 75_000;

export function parsePublicProperty(value: unknown, origin: URL): PublicProperty {
  if (!isRecord(value)) throw new Error("Invalid property record");

  const { id, title, location, price, bedrooms, area_sqft, property_type, image, facing } = value;
  if (
    typeof id !== "string" ||
    typeof title !== "string" ||
    typeof location !== "string" ||
    !isNullableNumber(price) ||
    !isNullableNumber(bedrooms) ||
    !isNullableNumber(area_sqft) ||
    (property_type !== "flat" && property_type !== "independent_house" && property_type !== "plot")
  ) {
    throw new Error("Invalid public property fields");
  }

  const imageUrl = typeof image === "string" && COVER_PATH.test(image)
    ? new URL(image, origin).href
    : null;
  const direction = typeof facing === "string" && Object.hasOwn(facingDirections, facing)
    ? facing as keyof typeof facingDirections
    : null;
  return { id, title, location, price, bedrooms, area_sqft, property_type, imageUrl, facing: direction };
}

export async function requestPublicProperties(
  path: string,
  query?: URLSearchParams,
  init?: Pick<RequestInit, "method" | "headers" | "body">,
) {
  const origin = new URL(process.env.LEIA_API_ORIGIN ?? "");
  const localHttp =
    origin.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(origin.hostname);
  if (
    (!localHttp && origin.protocol !== "https:") ||
    origin.username ||
    origin.password ||
    origin.pathname !== "/" ||
    origin.search ||
    origin.hash
  ) {
    throw new Error("Invalid properties API origin");
  }

  const internal = process.env.LEIA_INTERNAL_API_ORIGIN;
  if (internal && internal !== "http://api:8000") {
    throw new Error("Invalid internal API origin");
  }
  // Keep public media URLs on the approved HTTPS origin, even when server
  // requests to FastAPI use the private Compose network.
  const url = new URL(internal || origin);
  url.pathname = path;
  if (query) url.search = query.toString();
  const response = await fetch(url, {
    ...init,
    cache: "no-store",
    redirect: "error",
    signal: AbortSignal.timeout(LISTINGS_TIMEOUT_MS),
  });

  return { response, origin };
}

export async function getPublicProperties(filters: PropertyFilters): Promise<PropertyResult> {
  try {
    const { response, origin } = await requestPublicProperties("/properties", propertyQuery(filters));
    if (!response.ok) {
      console.warn("LEIA properties API returned HTTP %d", response.status);
      return { status: "unavailable" };
    }

    const data: unknown = await response.json();
    if (!isRecord(data) || !Array.isArray(data.properties)) {
      console.warn("LEIA properties API returned an invalid response");
      return { status: "unavailable" };
    }

    return { status: "ready", properties: data.properties.map((property) => parsePublicProperty(property, origin)) };
  } catch (error) {
    const timedOut = error instanceof Error && error.name === "TimeoutError";
    console.warn(timedOut ? "LEIA properties API request timed out" : "LEIA properties API request failed");
    return { status: "unavailable" };
  }
}
