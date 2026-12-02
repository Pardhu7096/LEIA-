"use server";

import { headers } from "next/headers";
import { previewAllows } from "./preview-gate";
import { isRecord, requestPublicProperties } from "./properties";

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

type RoomTour = { id: string; room: string; url: string };

export async function loadPropertyRoomTours(propertyId: string): Promise<RoomTour[] | null> {
  // Server Functions check the preview gate themselves, not only through the proxy.
  if (!previewAllows((await headers()).get("authorization"))) return null;
  if (typeof propertyId !== "string" || !uuid.test(propertyId)) return [];

  try {
    const { response, origin } = await requestPublicProperties(
      `/properties/${propertyId.toLowerCase()}/panoramas`,
    );
    if (!response.ok) return null;

    const data: unknown = await response.json();
    if (!Array.isArray(data)) return null;

    const tours: RoomTour[] = [];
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
