import { AskLeia } from "@/components/ask-leia";
import { randomUUID } from "node:crypto";
import Image from "next/image";
import Link from "next/link";
import { ConsultationForm } from "@/components/consultation-form";
import { publicConsultationsEnabled, publicContactPhone } from "@/lib/consultations";
import { NearbyPlaces } from "@/components/nearby-places";
import { PropertyPanorama } from "@/components/property-panorama";
import { PropertyShare } from "@/components/property-share";
import { facingDirections, propertyTypes } from "@/lib/property-filters";
import { formatNumber, formatPrice } from "@/lib/property-display";
import { amenityLabels, amenitySources, type PublicPropertyDetail } from "@/lib/property-detail";

function PropertyGallery({ property }: { property: PublicPropertyDetail }) {
  const hero = property.imageUrl ?? property.gallery[0]?.imageUrl;
  const photos = property.gallery.filter((photo) => photo.imageUrl !== hero);

  return (
    <section aria-label="Property photos">
      <div className="relative aspect-[16/10] overflow-hidden rounded-2xl border border-line bg-mint">
        {hero ? (
          <Image src={hero} alt={`Published photo of ${property.title}`} fill unoptimized loading="eager" className="object-cover" />
        ) : (
          <div className="cover-blank grid h-full place-items-center">
            <p className="rounded-full bg-surface px-4 py-2 text-sm font-medium text-muted">No property photos available</p>
          </div>
        )}
      </div>
      {!!photos.length && (
        <div className="mt-7">
          <h2 className="mb-4 font-display text-3xl tracking-tight">Gallery</h2>
          <ul className="grid grid-cols-2 gap-3 sm:gap-5">
            {photos.map((photo) => (
              <li key={photo.id}>
                <a href={photo.imageUrl} className="group block overflow-hidden rounded-2xl border border-line bg-surface">
                  <div className="relative aspect-[4/3] overflow-hidden bg-mint">
                    <Image src={photo.imageUrl} alt="" fill unoptimized className="object-cover" />
                  </div>
                  <p className="break-words px-4 py-3 text-sm font-medium text-brand group-hover:underline">{photo.room}</p>
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

export function PropertyDetail({ property }: { property: PublicPropertyDetail }) {
  const consultationsEnabled = publicConsultationsEnabled();
  const contactPhone = consultationsEnabled ? null : publicContactPhone();
  const facts = [
    property.bedrooms !== null && property.property_type !== "plot"
      ? { label: "Bedrooms", value: formatNumber(property.bedrooms) }
      : null,
    property.area_sqft !== null
      ? { label: "Area", value: `${formatNumber(property.area_sqft)} sq ft` }
      : null,
    property.facing
      ? { label: "Facing", value: facingDirections[property.facing] }
      : null,
  ].filter((fact) => fact !== null);

  return (
    <article className="page-width py-8 sm:py-12">
      <Link href="/properties" className="text-sm font-semibold text-brand">
        <span aria-hidden="true">← </span>All properties
      </Link>
      <header className="mt-5 flex flex-wrap items-end justify-between gap-5 border-b border-line pb-6">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-brand">{propertyTypes[property.property_type]}</p>
          <h1 className="mt-2 break-words font-display text-4xl leading-tight tracking-[-0.04em] sm:text-6xl">
            {property.title}
          </h1>
          {property.location && <p className="mt-2 break-words text-base text-muted">{property.location}</p>}
        </div>
        <PropertyShare />
      </header>
      <div className="mt-7 grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(17rem,22rem)] lg:gap-8">
        <div className="grid min-w-0 grid-cols-1 gap-5 lg:col-start-2 lg:row-start-1">
          <aside aria-labelledby="overview-heading" className="state-panel min-w-0">
            <h2 id="overview-heading" className="font-display text-2xl tracking-tight">Property overview</h2>
            {property.price !== null && (
              <p className="mt-4 break-words text-2xl font-semibold tracking-tight text-brand">
                {formatPrice(property.price)}
              </p>
            )}
            {!!facts.length && (
              <dl className="mt-5 divide-y divide-line border-t border-line">
                {facts.map(({ label, value }) => (
                  <div key={label} className="flex justify-between gap-2 py-3 text-sm">
                    <dt className="text-muted">{label}</dt>
                    <dd className="font-semibold">{value}</dd>
                  </div>
                ))}
              </dl>
            )}
            {consultationsEnabled && (
              <a href="#consultation" className="primary-action mt-5 w-full">
                Book a Consultation <span aria-hidden="true">↓</span>
              </a>
            )}
            {contactPhone && (
              <a href={`tel:${contactPhone}`} className="primary-action mt-5 w-full">
                Call LEIA {contactPhone}
              </a>
            )}
          </aside>
          <AskLeia
            phone={publicContactPhone()}
            publicSearch={process.env.LEIA_WEB_PUBLIC_SEARCH === "true"}
            key={property.id}
            origin={process.env.LEIA_API_ORIGIN || ""}
            consultations={consultationsEnabled}
            listing={{
              title: property.title,
              location: property.location || "",
              type: propertyTypes[property.property_type],
              price: property.price === null ? "" : formatPrice(property.price),
              bedrooms: property.property_type === "plot" ? "not applicable" : facts.find(f => f.label === "Bedrooms")?.value || "",
              area: facts.find(f => f.label === "Area")?.value || "",
              facing: facts.find(f => f.label === "Facing")?.value || "",
              amenities: property.amenities.map(key => amenityLabels[key]),
              source: amenitySources[property.amenitySource],
            }}
          />
        </div>

        <div className="grid min-w-0 gap-6 lg:col-start-1 lg:row-start-1">
          <PropertyGallery property={property} />
          <PropertyPanorama key={property.id} propertyId={property.id} />
          <NearbyPlaces key={`nearby-${property.id}`} propertyId={property.id} origin={process.env.LEIA_API_ORIGIN || ""} />

          {consultationsEnabled && (
            <ConsultationForm propertyId={property.id} propertyTitle={property.title} requestId={randomUUID()} />
          )}

          <section aria-labelledby="amenities-heading" className="state-panel">
            <h2 id="amenities-heading" className="font-display text-3xl tracking-tight">Amenities</h2>
            {property.amenities.length ? (
              <>
                <ul className="mt-4 flex flex-wrap gap-2">
                  {property.amenities.map((amenity) => (
                    <li key={amenity} className="rounded-full bg-mint px-3 py-1.5 text-sm font-medium text-brand">
                      {amenityLabels[amenity]}
                    </li>
                  ))}
                </ul>
                <p className="mt-3 text-sm text-muted">{amenitySources[property.amenitySource]}</p>
              </>
            ) : <p className="mt-3 text-sm text-muted">No amenities are listed for this property.</p>}
          </section>

          {property.location.trim() && (
            <section aria-labelledby="location-heading" className="state-panel">
              <h2 id="location-heading" className="font-display text-3xl tracking-tight">Location</h2>
              <p className="mt-3 break-words text-muted">{property.location}</p>
              <button type="submit" form="ask-leia-map" className="secondary-action mt-4">
                View area map in Ask LEIA
              </button>
            </section>
          )}
        </div>
      </div>
    </article>
  );
}
