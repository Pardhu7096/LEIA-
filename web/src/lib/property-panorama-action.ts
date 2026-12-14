"use server";

import { isRecord, requestPublicProperties } from "./properties";

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

type PropertyTour = { id: string; room: string; url: string };

export async function loadPropertyTours(propertyId: string): Promise<PropertyTour[] | null> {
  if (typeof propertyId !== "string" || !uuid.test(propertyId)) return [];

  try {
    const { response, origin } = await requestPublicProperties(
      `/properties/${propertyId.toLowerCase()}/panoramas`,
      new URLSearchParams({ include_whole_home: "true" }),
    );
    if (!response.ok) return null;

    const data: unknown = await response.json();
    if (!Array.isArray(data)) return null;

    const tours: PropertyTour[] = [];
    for (const entry of data as unknown[]) {
      if (!isRecord(entry) || typeof entry.id !== "string" || !uuid.test(entry.id) ||
        typeof entry.room !== "string" || !entry.room.trim() ||
        entry.tour !== `/property-media/${entry.id}/tour`) {
        return null;
      }
      tours.push({ id: entry.id, room: entry.room, url: new URL(entry.tour, origin).href });
    }
    return tours;
  } catch {
    return null;
  }
}
