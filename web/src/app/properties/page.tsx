import type { Metadata } from "next";
import { Suspense } from "react";
import { PropertyFilterForm } from "@/components/property-filters";
import { PropertyResults, ResultsLoading } from "@/components/property-results";
import { propertyQuery, readPropertyFilters } from "@/lib/property-filters";

const description = "Browse available houses, flats and plots with LEIA. Filter by locality, price, bedrooms, property type, and more.";

export async function generateMetadata({ searchParams }: PageProps<"/properties">): Promise<Metadata> {
  const params = await searchParams;

  return {
    title: "Browse properties in Visakhapatnam",
    description,
    openGraph: { title: "Browse properties in Visakhapatnam | LEIA", description, type: "website" },
    robots: Object.keys(params).length ? { index: false, follow: true } : undefined,
  };
}

export default async function PropertiesPage({ searchParams }: PageProps<"/properties">) {
  const { filters, issue } = readPropertyFilters(await searchParams);
  const query = propertyQuery(filters).toString();

  return (
    <section className="page-width py-8 sm:py-12" aria-labelledby="properties-heading">
      <div className="mb-7 rounded-3xl border border-line bg-mint px-6 py-8 sm:mb-9 sm:px-10 sm:py-10">
        <h1 id="properties-heading" className="font-display text-4xl tracking-[-0.045em] sm:text-6xl">Available properties</h1>
        <p className="mt-3 max-w-xl text-sm leading-relaxed text-muted sm:text-base">Search by locality, budget, or property type to find a place that fits.</p>
      </div>
      <div className="grid gap-6 lg:grid-cols-[minmax(17.5rem,20rem)_minmax(0,1fr)] lg:gap-8">
        <PropertyFilterForm key={query} filters={filters} />
        <section className="min-w-0" aria-labelledby="results-heading">
          <h2 id="results-heading" className="mb-2 font-display text-3xl tracking-tight">Search results</h2>
          {issue ? (
            <p className="state-panel mt-4 text-sm text-muted" role="alert">{issue}</p>
          ) : (
            <Suspense key={query} fallback={<ResultsLoading />}>
              <PropertyResults filters={filters} />
            </Suspense>
          )}
        </section>
      </div>
    </section>
  );
}
