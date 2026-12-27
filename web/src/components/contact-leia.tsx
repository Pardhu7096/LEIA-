export function ContactLeia({ phone }: { phone: string | null }) {
  return (
    <div className="flex items-center flex-wrap gap-4 text-brand text-sm font-semibold">
      {phone && <a className="primary-action" href={`tel:${phone}`}>Call LEIA</a>}
      <a className="underline underline-offset-4" href="mailto:leiapropertiesm9@gmail.com?subject=Vizag%20property%20enquiry">Email LEIA</a>
    </div>
  );
}
