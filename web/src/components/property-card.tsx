import Image from "next/image";
import type { PublicProperty } from "@/lib/properties";
import { facingDirections, propertyTypes } from "@/lib/property-filters";

const currency = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});
const number = new Intl.NumberFormat("en-IN");

export function PropertyCard({ property, eagerCover }: { property: PublicProperty; eagerCover: boolean }) {
  const facts = [
    property.bedrooms !== null && property.property_type !== "plot"
      ? { label: "Bedrooms", value: number.format(property.bedrooms) }
      : null,
    property.area_sqft !== null
      ? { label: "Area", value: `${number.format(property.area_sqft)} sq ft` }
      : null,
    property.facing ? { label: "Facing", value: facingDirections[property.facing] } : null,
  ].filter((fact) => fact !== null);

  return (
    <article className="group flex h-full min-w-0 flex-col overflow-hidden rounded-2xl border border-line bg-surface">
      <div className="relative aspect-[16/10] overflow-hidden bg-mint">
        {property.imageUrl ? (
          <Image
            src={property.imageUrl}
            alt={`Cover photo of ${property.title}`}
            fill
            unoptimized
            loading={eagerCover ? "eager" : "lazy"}
            className="object-cover"
          />
        ) : (
          <div className="cover-blank grid h-full place-items-center">
            <p className="rounded-full bg-surface px-4 py-2 text-xs font-medium text-muted">No cover photo available</p>
          </div>
        )}
      </div>
      <div className="flex flex-1 flex-col p-5 sm:p-6">
        <p className="text-xs font-semibold tracking-wide text-brand">{propertyTypes[property.property_type]}</p>
        <h3 className="mt-2 break-words font-display text-[1.65rem] leading-tight tracking-tight">{property.title}</h3>
        {property.location && <p className="mt-1.5 break-words text-sm text-muted">{property.location}</p>}
        {property.price !== null && (
          <p className="mt-5 text-xl font-semibold tracking-tight text-brand">{currency.format(property.price)}</p>
        )}
        {!!facts.length && (
          <dl className="mt-auto flex flex-wrap gap-x-5 gap-y-3 pt-5">
            {facts.map(({ label, value }) => (
              <div key={label} className="border-l border-line pl-2.5">
                <dt className="text-xs text-muted">{label}</dt>
                <dd className="mt-0.5 text-sm font-semibold">{value}</dd>
              </div>
            ))}
          </dl>
        )}
      </div>
    </article>
  );
}
