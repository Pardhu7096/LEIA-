"use client";

import { useId, useState, useTransition } from "react";
import { loadPropertyRoomTours } from "@/lib/property-panorama-action";

type Tours = NonNullable<Awaited<ReturnType<typeof loadPropertyRoomTours>>>;

export function PropertyPanorama({ propertyId }: { propertyId: string }) {
  const headingId = useId();
  const roomId = useId();
  const [isPending, startTransition] = useTransition();
  const [tours, setTours] = useState<Tours | null | undefined>(undefined);
  const [selectedId, setSelectedId] = useState("");
  const selected = tours?.find((tour) => tour.id === selectedId) ?? tours?.[0];

  function openTour() {
    startTransition(async () => {
      try {
        setTours(await loadPropertyRoomTours(propertyId));
      } catch {
        setTours(null);
      }
    });
  }

  return (
    <section aria-labelledby={headingId} className="state-panel min-w-0">
      <h2 id={headingId} className="font-display text-3xl tracking-tight">360° property tour</h2>
      <div role="status">
        {isPending && <p className="mt-3 text-sm text-muted">Loading room tours…</p>}
        {!isPending && tours === null && (
          <p className="mt-3 text-sm text-muted">Room tours are temporarily unavailable.</p>
        )}
        {tours?.length === 0 && (
          <p className="mt-3 text-sm text-muted">No 360° panoramas are available for this property.</p>
        )}
      </div>
      {!tours && (
        <button type="button" className="secondary-action mt-4" onClick={openTour} disabled={isPending}>
          {tours === null ? "Try again" : "Explore in 360°"}
        </button>
      )}
      {selected && (
        <>
          <label htmlFor={roomId} className="mt-4 block text-sm font-semibold">Room</label>
          <select id={roomId} value={selected.id} onChange={(event) => setSelectedId(event.target.value)}
            className="mt-2 min-h-11 w-full rounded-lg border border-line bg-surface px-3 text-sm sm:w-auto sm:max-w-full">
            {tours?.map((tour) => <option key={tour.id} value={tour.id}>{tour.room}</option>)}
          </select>
          <p className="mt-3 text-sm text-muted">Drag or swipe to look around. Use the viewer controls to zoom.</p>
          <iframe key={selected.id} title={`360° panorama of ${selected.room}`} src={selected.url}
            loading="lazy" allowFullScreen referrerPolicy="no-referrer" sandbox="allow-scripts allow-same-origin"
            className="mt-3 block h-[clamp(16rem,52vw,30rem)] w-full rounded-xl border border-line bg-mint" />
          <a href={selected.url} target="_blank" rel="noreferrer" className="secondary-action mt-3">
            Open room tour in a new tab <span aria-hidden="true">↗</span>
          </a>
        </>
      )}
    </section>
  );
}
