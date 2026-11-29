import Link from "next/link";

export default function HomePage() {
  return (
    <div className="page-width py-10 sm:py-16">
      <section className="overflow-hidden rounded-3xl border border-line bg-mint px-6 py-16 sm:px-14 sm:py-24 lg:px-20">
        <h1 className="max-w-2xl text-4xl font-semibold tracking-tight sm:text-6xl lg:text-7xl">
          Find a property with LEIA
        </h1>
        <p className="mt-5 max-w-md text-base leading-relaxed text-muted sm:text-lg">
          Explore available listings and compare prices, locations, and property sizes.
        </p>
        <Link href="/properties" className="primary-action mt-8">
          Browse properties
        </Link>
      </section>
    </div>
  );
}
