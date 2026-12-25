import "server-only";

import { cache } from "react";
import {
  isRecord,
  parsePublicProperty,
  requestPublicProperties,
  type PublicProperty,
} from "./properties";

const propertyId = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export const amenityLabels = {
  gym: "Gym",
  pool: "Swimming pool",
  clubhouse: "Clubhouse",
  garden: "Garden",
  play_area: "Children’s play area",
  community_hall: "Community hall",
} as const;

export const amenitySources = {
  unknown: "Source not recorded",
  observed: "Observed by the agent",
  owner_reported: "Reported by the owner",
  document_checked: "Verified from documents",
} as const;

type GalleryPhoto = { id: string; room: string; imageUrl: string };

export type PublicPropertyDetail = PublicProperty & {
  amenities: (keyof typeof amenityLabels)[];
  amenitySource: keyof typeof amenitySources;
  gallery: GalleryPhoto[];
};

type DetailResult =
  | { status: "ready"; property: PublicPropertyDetail }
  | { status: "missing" | "unavailable" };

function parseDetail(value: unknown, origin: URL, id: string): PublicPropertyDetail {
  if (!isRecord(value) || value.id !== id || !Array.isArray(value.amenities) ||
    !Array.isArray(value.gallery) || typeof value.amenity_source !== "string" ||
    !Object.hasOwn(amenitySources, value.amenity_source)) {
    throw new Error("Invalid public property detail");
  }

  const amenities = value.amenities.map((amenity: unknown) => {
    if (typeof amenity !== "string" || !Object.hasOwn(amenityLabels, amenity)) {
      throw new Error("Invalid public amenity");
    }
    return amenity as keyof typeof amenityLabels;
  });

  const gallery = value.gallery.map((photo: unknown): GalleryPhoto => {
    if (!isRecord(photo) || typeof photo.id !== "string" || !propertyId.test(photo.id) ||
      typeof photo.room !== "string" || photo.image !== `/property-media/${photo.id}`) {
      throw new Error("Invalid public gallery photo");
    }
    return { id: photo.id, room: photo.room, imageUrl: new URL(photo.image, origin).href };
  });

  return {
    ...parsePublicProperty(value, origin),
    amenities: [...new Set(amenities)],
    amenitySource: value.amenity_source as keyof typeof amenitySources,
    gallery,
  };
}

// Metadata and the page share the same in-flight fetch during a render.
export const getPublicPropertyDetail = cache(async (id: string): Promise<DetailResult> => {
  if (!propertyId.test(id)) return { status: "missing" };
  const normalizedId = id.toLowerCase();

  try {
    const { response, origin } = await requestPublicProperties(`/properties/${normalizedId}`);
    if (response.status === 404) return { status: "missing" };
    if (!response.ok) {
      console.warn("LEIA property detail API returned HTTP %d", response.status);
      return { status: "unavailable" };
    }

    return { status: "ready", property: parseDetail(await response.json(), origin, normalizedId) };
  } catch (error) {
    const timedOut = error instanceof Error && error.name === "TimeoutError";
    console.warn(timedOut ? "LEIA property detail API request timed out" : "LEIA property detail API request failed");
    return { status: "unavailable" };
  }
});
