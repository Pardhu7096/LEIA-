import { ResultsLoading } from "@/components/property-results";

export default function PropertiesLoading() {
  return (
    <section className="page-width py-8 sm:py-12" aria-labelledby="properties-heading">
      <div className="mb-7 rounded-3xl border border-line bg-mint px-6 py-8 sm:px-10 sm:py-10">
        <h1 id="properties-heading" className="font-display text-4xl tracking-[-0.045em] sm:text-6xl">Available properties</h1>
      </div>
      <ResultsLoading />
    </section>
  );
}
