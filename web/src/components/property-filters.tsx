import Form from "next/form";
import Link from "next/link";
import type { ReactNode } from "react";
import { facingDirections, filterLabels, type FilterName, type PropertyFilters, propertyTypes, sortOptions } from "@/lib/property-filters";

function Field({ name, children, label = filterLabels[name] }: {
  name: FilterName;
  children: ReactNode;
  label?: string;
}) {
  return (
    <label className="grid min-w-0 gap-1.5 text-sm font-medium text-ink" htmlFor={name}>
      {label}
      {children}
    </label>
  );
}

function FilterSelect({ name, value, options, emptyLabel }: {
  name: FilterName;
  value?: string;
  options: Record<string, string>;
  emptyLabel?: string;
}) {
  return (
    <Field name={name}>
      <select id={name} name={name} defaultValue={value ?? ""} className="form-control">
        {emptyLabel && <option value="">{emptyLabel}</option>}
        {Object.entries(options).map(([id, label]) => <option value={id} key={id}>{label}</option>)}
      </select>
    </Field>
  );
}

function NumberFilter({ name, value, label, min, max }: {
  name: FilterName;
  value?: string;
  label?: string;
  min: number;
  max?: number;
}) {
  return (
    <Field name={name} label={label}>
      <input id={name} name={name} type="number" inputMode="numeric" min={min} max={max} step={1}
        defaultValue={value} placeholder="Any" className="form-control" />
    </Field>
  );
}

export function PropertyFilterForm({ filters }: { filters: PropertyFilters }) {
  const advanced = [filters.facing, filters.min_area_sqft, filters.max_area_sqft, filters.parking, filters.power_backup].some(Boolean);

  return (
    <aside aria-labelledby="filters-heading" className="self-start rounded-2xl border border-line bg-surface p-5 sm:p-6">
      <div className="mb-5 flex items-center justify-between gap-3">
        <h2 id="filters-heading" className="font-display text-2xl tracking-tight">Filters</h2>
        <Link href="/properties" className="text-sm font-semibold text-brand underline decoration-brand/30 underline-offset-4">
          Reset
        </Link>
      </div>
      <Form action="/properties" prefetch={false} className="grid gap-5">
        <Field name="location">
          <input id="location" name="location" type="search" maxLength={100}
            defaultValue={filters.location} placeholder="e.g. Pendurthi" className="form-control" />
        </Field>
        <div className="grid grid-cols-2 gap-3 sm:gap-4">
          <FilterSelect name="property_type" value={filters.property_type} options={propertyTypes} emptyLabel="Any type" />
          <NumberFilter name="bedrooms" value={filters.bedrooms} min={1} max={20} />
        </div>
        <fieldset className="grid grid-cols-2 gap-3 sm:gap-4">
          <legend className="mb-2 text-sm font-semibold">Budget (₹)</legend>
          <NumberFilter name="min_price" value={filters.min_price} label="Minimum" min={0} />
          <NumberFilter name="max_price" value={filters.max_price} label="Maximum" min={0} />
        </fieldset>
        <FilterSelect name="sort" value={filters.sort ?? "newest"} options={sortOptions} />
        <details open={advanced || undefined} className="border-t border-line pt-4">
          <summary className="cursor-pointer text-sm font-semibold text-brand">More filters</summary>
          <div className="mt-4 grid gap-4">
            <FilterSelect name="facing" value={filters.facing} options={facingDirections} emptyLabel="Any direction" />
            <fieldset className="grid grid-cols-2 gap-3 sm:gap-4">
              <legend className="mb-2 text-sm font-semibold">Area (sq ft)</legend>
              <NumberFilter name="min_area_sqft" value={filters.min_area_sqft} label="Minimum" min={1} max={1_000_000} />
              <NumberFilter name="max_area_sqft" value={filters.max_area_sqft} label="Maximum" min={1} max={1_000_000} />
            </fieldset>
            <div className="grid gap-2 text-sm">
              <label className="flex items-center gap-2.5">
                <input type="checkbox" name="parking" value="true" defaultChecked={filters.parking === "true"} className="size-4 accent-brand" />
                Parking available
              </label>
              <label className="flex items-center gap-2.5">
                <input type="checkbox" name="power_backup" value="true" defaultChecked={filters.power_backup === "true"} className="size-4 accent-brand" />
                Power backup available
              </label>
            </div>
          </div>
        </details>
        <button type="submit" className="primary-action w-full">Apply filters <span aria-hidden="true">→</span></button>
      </Form>
    </aside>
  );
}
