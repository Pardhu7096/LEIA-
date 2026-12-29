export const nearbyCategories = [
  ["schools", "Schools"], ["bus_stops", "Bus stops"], ["groceries", "Groceries"],
  ["hospitals", "Hospitals"], ["temples", "Temples"],
] as const;

export type NearbyCategory = typeof nearbyCategories[number][0];
export type NearbyPlace = {
  id: string; name: string; address: string | null;
  directionsUrl: string | null; attributions: string[];
};
export type NearbyResult = { status: "ready" | "missing_pin"; places: NearbyPlace[] };
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

function record(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

export function nearbyUrl(origin: string, propertyId: string, category: NearbyCategory) {
  const url = new URL(origin);
  const local = url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if ((!local && url.protocol !== "https:") || url.username || url.password ||
      url.pathname !== "/" || url.search || url.hash || !uuid.test(propertyId) ||
      !nearbyCategories.some(([id]) => id === category)) throw new Error("Invalid nearby request");
  url.pathname = "/properties/" + propertyId.toLowerCase() + "/nearby-public";
  url.searchParams.set("category", category);
  return url;
}

function directions(value: unknown): string | null {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value);
    if (url.origin !== "https://www.google.com" || url.username || url.password ||
        url.pathname !== "/maps/dir/" || url.hash || url.searchParams.get("api") !== "1" ||
        !url.searchParams.get("destination") || !url.searchParams.get("destination_place_id") ||
        [...url.searchParams.keys()].some(key => !["api","destination","destination_place_id"].includes(key))) return null;
    return url.href;
  } catch { return null; }
}

export function parseNearby(value: unknown): NearbyResult {
  if (!record(value) || (value.status !== "ready" && value.status !== "missing_pin") ||
      !Array.isArray(value.places) || value.places.length > 5 ||
      (value.status === "missing_pin" && value.places.length)) throw new Error("Invalid nearby response");
  const places = value.places.map((p: unknown): NearbyPlace => {
    if (!record(p) || typeof p.id !== "string" || !p.id || typeof p.name !== "string" ||
        !p.name.trim() || (p.address !== null && typeof p.address !== "string") ||
        !Array.isArray(p.attributions)) throw new Error("Invalid nearby place");
    return { id: p.id, name: p.name, address: p.address, directionsUrl: directions(p.directions_url),
      attributions: p.attributions.flatMap((a: unknown) => record(a) && typeof a.provider === "string" ? [a.provider] : []) };
  });
  return { status: value.status, places };
}
