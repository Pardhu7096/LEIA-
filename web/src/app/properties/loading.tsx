export default function PropertiesLoading() {
  return (
    <section className="page-width py-10 sm:py-16" aria-labelledby="properties-heading">
      <h1 id="properties-heading" className="mb-8 text-4xl font-semibold tracking-tight sm:text-5xl">
        Available properties
      </h1>
      <div role="status" className="state-panel text-muted">
        <p>Loading properties…</p>
        <p className="mt-1 text-sm">This can take about a minute if the listings service is starting.</p>
      </div>
    </section>
  );
}
