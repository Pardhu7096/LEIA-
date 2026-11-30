import type { Metadata } from "next";
import Form from "next/form";
import Link from "next/link";

export const metadata: Metadata = {
  title: { absolute: "LEIA | Find property in Visakhapatnam" },
  description: "Find houses, flats and plots in Visakhapatnam. Search available LEIA properties by locality, budget, bedrooms and more.",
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

export default function HomePage() {
  return (
    <div className="page-width pb-6 pt-6 sm:pt-10">
      <section className="grid grid-cols-1 overflow-hidden rounded-[1.85rem] border border-line bg-[#edf0e5] lg:grid-cols-[1.14fr_1fr]">
        <div className="min-w-0 px-6 pb-8 pt-9 sm:px-12 sm:pb-12 sm:pt-14 lg:py-17 xl:px-15">
          <h1 className="max-w-[13ch] font-display text-[clamp(2.05rem,10.5vw,2.65rem)] sm:text-[clamp(2.65rem,6vw,5.15rem)] leading-[0.99] tracking-[-0.055em]">
            Find your place in <span className="text-brand">Visakhapatnam.</span>
          </h1>
          <p className="mt-5 max-w-md text-base leading-relaxed text-muted sm:text-lg">
            Explore available homes and plots by locality, budget, and the space you need.
          </p>
          <Form action="/properties" prefetch={false} className="mt-7 grid max-w-xl gap-2 rounded-2xl border border-line bg-surface p-2.5 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:rounded-full sm:p-2">
            <label className="flex min-w-0 flex-col px-3 py-1.5 sm:pl-5">
              <span className="text-xs font-semibold text-ink">Locality or city</span>
              <input name="location" type="search" maxLength={100} placeholder="e.g. Pendurthi"
                className="mt-1 min-w-0 rounded-sm text-base placeholder:text-muted" />
            </label>
            <button type="submit" className="primary-action sm:self-stretch">Search properties <span aria-hidden="true">→</span></button>
          </Form>
        </div>
        <div className="hero-art sm:min-h-[17rem] lg:min-h-full" aria-hidden="true">
          <div className="hero-arch" />
        </div>
      </section>

      <section className="py-9 sm:py-13" aria-labelledby="browse-heading">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-3 sm:mb-7">
          <h2 id="browse-heading" className="font-display text-3xl tracking-tight sm:text-4xl">Browse by property type</h2>
          <Link href="/properties" className="text-sm font-semibold text-brand underline decoration-brand/30 underline-offset-4">View all properties</Link>
        </div>
        <ul className="grid gap-3 sm:grid-cols-3 sm:gap-4">
          {categories.map(({ label, type, description }) => (
            <li key={type}>
              <Link href={{ pathname: "/properties", query: { property_type: type } }}
                className="group flex h-full min-h-25 items-center justify-between gap-3 rounded-2xl border border-line bg-surface px-5 py-5 transition-colors hover:border-brand hover:bg-mint sm:px-6">
                <div>
                  <h3 className="font-display text-xl tracking-tight sm:text-2xl">{label}</h3>
                  <p className="mt-1 text-sm text-muted">{description}</p>
                </div>
                <span aria-hidden="true" className="grid size-9 shrink-0 place-items-center rounded-full border border-line text-brand transition-colors group-hover:border-brand">↗</span>
              </Link>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
