import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { PropertyDetail } from "@/components/property-detail";
import { getPublicPropertyDetail } from "@/lib/property-detail";
import { propertyTypes } from "@/lib/property-filters";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: PageProps<"/properties/[id]">): Promise<Metadata> {
  const { id } = await params;
  const result = await getPublicPropertyDetail(id);
  if (result.status !== "ready") {
    return {
      title: result.status === "missing" ? "Property not found" : "Property temporarily unavailable",
      robots: { index: false },
    };
  }

  const { property } = result;
  const title = property.location ? `${property.title} in ${property.location}` : property.title;
  const type = propertyTypes[property.property_type].toLowerCase();
  const description = `See details and available photos for ${property.title}, an available ${type} listing on LEIA.`;

  return {
    title,
    description,
    openGraph: { title, description, type: "website" },
  };
}

export default async function PropertyDetailPage({ params }: PageProps<"/properties/[id]">) {
  const { id } = await params;
  const result = await getPublicPropertyDetail(id);
  if (result.status === "missing") notFound();

  if (result.status !== "ready") {
    return (
      <section className="page-width py-12" aria-labelledby="detail-error">
        <div className="state-panel">
          <h1 id="detail-error" className="font-display text-4xl tracking-tight">Property details are temporarily unavailable</h1>
          <p role="status" className="mt-3 text-muted">We couldn’t load this listing. Try again in a moment.</p>
          <div className="mt-6 flex flex-wrap gap-3">
            <form action={`/properties/${encodeURIComponent(id)}`} method="get">
              <button type="submit" className="primary-action">Try again</button>
            </form>
            <Link href="/properties" className="secondary-action">Browse properties</Link>
          </div>
        </div>
      </section>
    );
  }

  return <PropertyDetail property={result.property} />;
}
