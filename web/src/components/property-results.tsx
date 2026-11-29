import Link from "next/link";
import { PropertyCard } from "@/components/property-card";
import { type PropertyFilters, propertyQuery } from "@/lib/property-filters";
import { getPublicProperties } from "@/lib/properties";

export function ResultsLoading() {
  return (
    <div>
      <p role="status" className="mb-4 text-sm text-muted">
        Loading properties. The listings service can take about a minute to start.
      </p>
      <div aria-hidden="true" className="grid gap-5 sm:grid-cols-2">
        {[0, 1].map((card) => (
          <div key={card} className="overflow-hidden rounded-2xl border border-line bg-surface motion-safe:animate-pulse">
            <div className="aspect-[16/10] bg-mint" />
            <div className="space-y-3 p-5 sm:p-6">
              <div className="h-3 w-1/4 rounded-full bg-mint" />
              <div className="h-5 w-3/4 rounded-full bg-mint" />
              <div className="h-3 w-1/2 rounded-full bg-mint" />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export async function PropertyResults({ filters }: { filters: PropertyFilters }) {
  const result = await getPublicProperties(filters);

  if (result.status === "unavailable") {
    return (
      <div className="state-panel">
        <h3 className="font-display text-2xl">Listings are temporarily unavailable</h3>
        <p role="status" className="mt-2 text-sm text-muted">We couldn’t load properties right now. Try again in a moment.</p>
        <form action="/properties" method="get" className="mt-5">
          {Array.from(propertyQuery(filters), ([name, value]) => (
            <input key={name} type="hidden" name={name} value={value} />
          ))}
          <button className="primary-action" type="submit">Try again</button>
        </form>
      </div>
    );
  }

  const { properties } = result;
  if (!properties.length) {
    return (
      <div className="state-panel">
        <h3 className="font-display text-2xl">No matching properties</h3>
        <p role="status" className="mt-2 text-sm text-muted">Try another locality or clear your filters to see what’s available.</p>
        <Link href="/properties" className="secondary-action mt-5">Clear filters</Link>
      </div>
    );
  }

  const count = properties.length;
  return (
    <>
      <p role="status" className="mb-4 text-sm text-muted">
        {count === 30 ? "Showing up to 30 matches" : `${count} ${count === 1 ? "property" : "properties"}`}
      </p>
      <ul className="grid gap-5 sm:grid-cols-2">
        {properties.map((property, index) => (
          <li key={property.id} className="min-w-0">
            <PropertyCard property={property} eagerCover={index === 0} />
          </li>
        ))}
      </ul>
    </>
  );
}
