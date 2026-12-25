export default function PropertyDetailLoading() {
  return (
    <section className="page-width py-8 sm:py-12">
      <p role="status" className="text-sm text-muted">Loading property details…</p>
      <div aria-hidden="true" className="mt-5 motion-safe:animate-pulse">
        <div className="h-10 w-2/3 max-w-lg rounded-lg bg-mint" />
        <div className="mt-7 grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
          <div className="aspect-[16/10] rounded-2xl bg-mint" />
          <div className="hidden h-44 rounded-2xl bg-mint lg:block" />
        </div>
      </div>
    </section>
  );
}
