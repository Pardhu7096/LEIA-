import type { Metadata } from "next";
import Image from "next/image";
import { getPublicProperties, type PublicProperty } from "@/lib/properties";

export const metadata: Metadata = { title: "Properties" };
export const dynamic = "force-dynamic";

const currency = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});

const number = new Intl.NumberFormat("en-IN");
const propertyTypes: Record<PublicProperty["property_type"], string> = {
  flat: "Flat",
  independent_house: "Independent house",
  plot: "Plot",
};

function PropertyCard({ property, eagerCover }: { property: PublicProperty; eagerCover: boolean }) {
  return (
    <article className="flex h-full flex-col overflow-hidden rounded-2xl border border-line bg-surface">
      {property.imageUrl ? (
        <Image
          src={property.imageUrl}
          alt={`Cover photo of ${property.title}`}
          width={640}
          height={360}
          unoptimized
          loading={eagerCover ? "eager" : "lazy"}
          className="aspect-video w-full object-cover"
        />
      ) : (
        <p className="grid aspect-video place-items-center bg-mint text-sm text-muted">
          No cover photo available
        </p>
      )}
      <div className="flex flex-1 flex-col p-6">
        <p className="text-sm font-semibold text-brand">{propertyTypes[property.property_type]}</p>
        <h2 className="mt-2 text-xl font-semibold">{property.title}</h2>
        {property.location && <p className="mt-1 text-sm text-muted">{property.location}</p>}
        {property.price !== null && (
          <p className="mt-5 text-xl font-semibold">{currency.format(property.price)}</p>
        )}
        <dl className="mt-auto flex flex-wrap gap-x-5 gap-y-2 pt-4 text-sm text-muted empty:hidden">
          {property.bedrooms !== null && property.property_type !== "plot" && (
            <div className="flex gap-1">
              <dt>Bedrooms</dt>
              <dd className="font-semibold text-ink">{number.format(property.bedrooms)}</dd>
            </div>
          )}
          {property.area_sqft !== null && (
            <div className="flex gap-1">
              <dt>Area</dt>
              <dd className="font-semibold text-ink">{number.format(property.area_sqft)} sq ft</dd>
            </div>
          )}
        </dl>
      </div>
    </article>
  );
}

export default async function PropertiesPage() {
  const result = await getPublicProperties();

  return (
    <section className="page-width py-10 sm:py-16" aria-labelledby="properties-heading">
      <h1 id="properties-heading" className="mb-8 text-4xl font-semibold tracking-tight sm:text-5xl">
        Available properties
      </h1>

      {result.status === "unavailable" ? (
        <div className="state-panel">
          <p role="status" className="text-muted">Listings are temporarily unavailable.</p>
          <form action="/properties" method="get" className="mt-4">
            <button className="primary-action" type="submit">Try again</button>
          </form>
        </div>
      ) : result.properties.length === 0 ? (
        <p role="status" className="state-panel text-muted">There are no available properties right now.</p>
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {result.properties.map((property, index) => (
            <li key={property.id}>
              <PropertyCard property={property} eagerCover={index === 0} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
