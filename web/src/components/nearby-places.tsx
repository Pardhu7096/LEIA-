"use client";

import { useEffect, useRef, useState } from "react";
import { nearbyCategories, nearbyUrl, parseNearby, type NearbyCategory, type NearbyResult } from "@/lib/nearby-places";

export function NearbyPlaces({ propertyId, origin }: { propertyId: string; origin: string }) {
  const [category, setCategory] = useState<NearbyCategory | null>(null);
  const [result, setResult] = useState<NearbyResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);

  async function load(next: NearbyCategory) {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setCategory(next);
    setResult(null);
    setError("");
    setBusy(true);
    try {
      const response = await fetch(nearbyUrl(origin, propertyId, next), {
        method: "GET", credentials: "omit", cache: "no-store", redirect: "error",
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
      });
      if (response.status === 429) throw new Error("Nearby search limit reached. Try again later.");
      if (response.status === 404) throw new Error("This listing is no longer available.");
      if (!response.ok) throw new Error("Nearby places are temporarily unavailable. Try again later.");
      const data = parseNearby(await response.json());
      if (!controller.signal.aborted) setResult(data);
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause instanceof Error && cause.constructor === Error
        ? cause.message : "Couldn't load nearby places. Try again.");
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return (
    <section id="nearby-places" aria-labelledby="nearby-heading" className="state-panel scroll-mt-6">
      <h2 id="nearby-heading" className="font-display text-3xl tracking-tight">Nearby places</h2>
      <p className="mt-3 text-sm text-muted">Explore everyday places within a 5 km search radius.</p>
      <div className="mt-4 flex flex-wrap gap-2">
        {nearbyCategories.map(([id, label]) => (
          <button key={id} type="button" aria-pressed={category === id} disabled={busy}
            className={category === id ? "primary-action" : "secondary-action"} onClick={() => void load(id)}>
            {label}
          </button>
        ))}
      </div>
      <div className="mt-4 text-sm" role="status">
        {busy ? "Looking for nearby places…" : error || (
          result?.status === "missing_pin" ? "A property location is not available yet." :
          result && !result.places.length ? "No places found in this category within 5 km." : ""
        )}
      </div>
      {!!result?.places.length && (
        <div className="mt-3">
          <p className="text-sm font-medium text-muted">Google Maps</p>
          <ul className="mt-2 divide-y divide-line">
            {result.places.map(place => (
              <li key={place.id} className="py-3">
                <p className="font-semibold break-words">{place.name}</p>
                {place.address && <p className="text-sm text-muted break-words">{place.address}</p>}
                {place.attributions.map((credit, i) => <p key={i} className="text-xs text-muted">{credit}</p>)}
                {place.directionsUrl && <a href={place.directionsUrl} target="_blank" rel="noopener noreferrer"
                  className="mt-2 inline-block text-sm font-semibold text-brand underline">Directions in Google Maps</a>}
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted">Directions start from your location, not the property’s private pin.</p>
        </div>
      )}
    </section>
  );
}
