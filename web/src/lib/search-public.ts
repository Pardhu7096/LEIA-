"use server";

import { getPublicProperties } from "./properties";
import { readPropertyFilters, propertyQuery, type PropertyFilters } from "./property-filters";
import { formatPrice } from "./property-display";

export async function searchPublic(input: PropertyFilters) {
  if (!input || typeof input !== "object" || Object.values(input).some(v => typeof v !== "string")) {
    return {reply: "Please check your filters.", properties: []};
  }
  const {filters, issue} = readPropertyFilters(input);
  if (issue) return {reply: issue, properties: []};
  const result = await getPublicProperties(filters);
  if (result.status !== "ready") return {reply: "Listings are temporarily unavailable. Please try again or contact LEIA.", properties: []};
  const summary = [filters.location, filters.property_type?.replaceAll("_"," "),
    filters.bedrooms && filters.bedrooms + " BHK", filters.facing && filters.facing + " facing",
    filters.min_price && "from " + formatPrice(Number(filters.min_price)),
    filters.max_price && "up to " + formatPrice(Number(filters.max_price))].filter(Boolean).join(" · ");
  const properties = result.properties.slice(0, 4).map(({id,title,price,location}) => ({id,title,price,location}));
  const reply = properties.length ? "Here are the latest matches." : summary
    ? "No current matches. Try changing the budget or locality, or contact LEIA."
    : "No properties are listed yet. Contact LEIA to discuss what you need.";
  return {reply: summary ? "Filters applied — " + summary + "\n" + reply : reply, properties,
    more: result.properties.length > 4 ? "/properties?" + propertyQuery(filters).toString() : undefined};
}
