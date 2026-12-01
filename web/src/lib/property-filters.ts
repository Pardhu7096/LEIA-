export const propertyTypes = {
  flat: "Flat",
  independent_house: "Independent house",
  plot: "Plot",
} as const;

export const facingDirections = {
  north: "North",
  northeast: "Northeast",
  east: "East",
  southeast: "Southeast",
  south: "South",
  southwest: "Southwest",
  west: "West",
  northwest: "Northwest",
} as const;

export const sortOptions = {
  newest: "Newest first",
  price_asc: "Price: low to high",
  price_desc: "Price: high to low",
  area_desc: "Largest area first",
} as const;

export const filterLabels = {
  location: "Locality or city",
  property_type: "Property type",
  bedrooms: "Bedrooms",
  min_price: "Minimum price",
  max_price: "Maximum price",
  facing: "Facing",
  min_area_sqft: "Minimum area",
  max_area_sqft: "Maximum area",
  parking: "Parking",
  power_backup: "Power backup",
  sort: "Sort order",
} as const;

export type FilterName = keyof typeof filterLabels;
export type PropertyFilters = Partial<Record<FilterName, string>>;
export type SearchParams = Record<string, string | string[] | undefined>;

const filterNames = Object.keys(filterLabels) as FilterName[];

function integerBetween(min: number, max = Number.MAX_SAFE_INTEGER) {
  return (value: string) =>
    /^\d+$/.test(value) && Number(value) >= min && Number(value) <= max;
}

const checks: Record<FilterName, (value: string) => boolean> = {
  location: (value) => value.length <= 100,
  property_type: (value) => Object.hasOwn(propertyTypes, value),
  bedrooms: integerBetween(1, 20),
  min_price: integerBetween(0),
  max_price: integerBetween(0),
  facing: (value) => Object.hasOwn(facingDirections, value),
  min_area_sqft: integerBetween(1, 1_000_000),
  max_area_sqft: integerBetween(1, 1_000_000),
  parking: (value) => value === "true",
  power_backup: (value) => value === "true",
  sort: (value) => Object.hasOwn(sortOptions, value),
};

export function readPropertyFilters(params: SearchParams) {
  const filters: PropertyFilters = {};
  const invalid: string[] = [];

  for (const name of filterNames) {
    const input = params[name];
    if (Array.isArray(input)) {
      invalid.push(filterLabels[name]);
      continue;
    }
    const value = input?.trim();
    if (!value) continue;
    if (checks[name](value)) filters[name] = value;
    else invalid.push(filterLabels[name]);
  }

  let issue: string | undefined;
  if (invalid.length) issue = `Check these filters and try again: ${invalid.join(", ")}.`;
  else if (filters.min_price && filters.max_price && Number(filters.min_price) > Number(filters.max_price)) {
    issue = "Minimum price must be less than or equal to maximum price.";
  } else if (filters.min_area_sqft && filters.max_area_sqft && Number(filters.min_area_sqft) > Number(filters.max_area_sqft)) {
    issue = "Minimum area must be less than or equal to maximum area.";
  }

  return { filters, issue };
}

export function propertyQuery(filters: PropertyFilters) {
  const query = new URLSearchParams();

  for (const name of filterNames) {
    const value = filters[name];
    if (value && !(name === "sort" && value === "newest")) query.set(name, value);
  }

  return query;
}
