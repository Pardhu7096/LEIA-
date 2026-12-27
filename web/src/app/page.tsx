import { publicContactPhone, publicConsultationsEnabled } from "@/lib/consultations";
import type { Metadata } from "next";
import { Arrow } from "@/components/arrow";
import { AskLeia } from "@/components/ask-leia";
import { Coast } from "@/components/coast";
import { getPublicProperties } from "@/lib/properties";
import { PropertyCard } from "@/components/property-card";
import { Suspense } from "react";
import Link from "next/link";

export const metadata: Metadata = {
  title: { absolute: "LEIA | Find property in Visakhapatnam" },
  description:
    "Find houses, flats and plots in Visakhapatnam. Search available LEIA properties by locality, budget, bedrooms and more.",
  openGraph: {
    title: "Find property in Visakhapatnam with LEIA",
    description: "Explore available houses, flats and plots by locality, budget and property type.",
    type: "website",
  },
};

const categories = [
  { label: "Independent houses", type: "independent_house", description: "Browse standalone homes." },
  { label: "Flats", type: "flat", description: "Explore apartment listings." },
  { label: "Plots", type: "plot", description: "Find land by locality and budget." },
] as const;

async function Latest() {
  const result = await getPublicProperties({ sort: "newest" });
  if (result.status !== "ready" || !result.properties.length) return (
    <p role="status" className="mt-6 text-center text-sm text-muted">
      {result.status === "ready" ? "No properties are listed yet. Contact LEIA for availability in your area." : "Listings are temporarily unavailable. Please try again shortly."}
    </p>
  );
  return (
    <section className="mt-12">
      <h2 className="font-display text-3xl mb-5">Latest in Vizag</h2>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {result.properties.slice(0, 3).map((property) => (
          <PropertyCard key={property.id} property={property} eagerCover={false} />
        ))}
      </div>
    </section>
  );
}

export const dynamic = "force-dynamic";

export default function HomePage() {
  return (
    <div className="page-width py-5">
      <section className="relative isolate overflow-hidden rounded-[2rem] bg-[#e5eee5]">
        <Coast />
        <div className="relative px-6 pt-9 pb-28 sm:px-12 sm:py-16">
          <p className="text-xs tracking-[0.2em] font-semibold text-brand">VISAKHAPATNAM · INDIA</p>
          <h1 className="font-display text-[clamp(2.6rem,6vw,5.5rem)] leading-[1.02] tracking-[-.055em] mt-6">
            Find your place
            <br />
            in <em className="text-brand">Vizag.</em>
          </h1>
          <p className="mt-5 max-w-xs text-muted">Explore homes and plots for sale across Visakhapatnam.</p>
          <Link href="/properties" className="primary-action mt-6">
            Browse properties <Arrow />
          </Link>
        </div>
      </section>
      <AskLeia phone={publicContactPhone()} publicSearch={process.env.LEIA_WEB_PUBLIC_SEARCH === "true"} consultations={publicConsultationsEnabled()} origin={process.env.LEIA_API_ORIGIN || ""} />
      <Suspense fallback={null}>
        <Latest />
      </Suspense>
      <section className="py-9 sm:py-13" aria-labelledby="browse-heading">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-3 sm:mb-7">
          <h2 id="browse-heading" className="font-display text-3xl tracking-tight sm:text-4xl">
            Browse by property type
          </h2>
          <Link
            href="/properties"
            className="text-sm font-semibold text-brand underline decoration-brand/30 underline-offset-4"
          >
            View all properties
          </Link>
        </div>
        <ul className="grid gap-3 sm:grid-cols-3 sm:gap-4">
          {categories.map(({ label, type, description }) => (
            <li key={type}>
              <Link
                href={{ pathname: "/properties", query: { property_type: type } }}
                className="group flex h-full min-h-25 items-center justify-between gap-3 rounded-2xl border border-line bg-surface px-5 py-5 transition-colors hover:border-brand hover:bg-mint sm:px-6"
              >
                <div>
                  <h3 className="font-display text-xl tracking-tight sm:text-2xl">{label}</h3>
                  <p className="mt-1 text-sm text-muted">{description}</p>
                </div>
                <span
                  aria-hidden="true"
                  className="grid size-9 shrink-0 place-items-center rounded-full border border-line text-brand transition-colors group-hover:border-brand"
                >
                  <Arrow />
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </section>
      <nav className="flex flex-wrap gap-2 items-center" aria-label="Explore localities">
        <strong className="mr-2">Explore by locality</strong>
        {["Pendurthi", "Vepagunta", "Madhurawada", "Rushikonda"].map((location) => (
          <Link
            key={location}
            className="secondary-action"
            href={{ pathname: "/properties", query: { location } }}
          >
            {location}
          </Link>
        ))}
      </nav>
    </div>
  );
}
