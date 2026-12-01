import Link from "next/link";

export default function PropertyNotFound() {
  return (
    <section className="page-width py-12" aria-labelledby="missing-property">
      <div className="state-panel">
        <h1 id="missing-property" className="font-display text-4xl tracking-tight">Property not found</h1>
        <p className="mt-3 text-muted">This listing may have moved or is no longer available.</p>
        <Link href="/properties" className="primary-action mt-6">Browse properties</Link>
      </div>
    </section>
  );
}
