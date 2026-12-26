import { useState } from "react";

export function AreaMap({ location, open = false }: { location: string; open?: boolean }) {
  const [visible, setVisible] = useState(open);
  const query = new URLSearchParams({ q: location, z: "14", output: "embed" });
  return (
    <div className="mt-2 w-full min-w-0 text-sm">
      <button
        type="button"
        aria-expanded={visible}
        aria-label={`${visible ? "Hide" : "Show"} area map for ${location}`}
        className="min-h-10 font-semibold text-brand underline underline-offset-4"
        onClick={() => setVisible(!visible)}
      >
        {visible ? "Hide map" : "Show area map"}
      </button>
      {visible && (
        <>
          <iframe
            title={`Area map of ${location}`}
            src={`https://www.google.com/maps?${query}`}
            referrerPolicy="no-referrer"
            className="block h-52 w-full rounded-xl border border-line bg-mint"
          />
          <p className="mt-1 text-xs text-muted">Approximate area only. Exact address unavailable.</p>
        </>
      )}
    </div>
  );
}
