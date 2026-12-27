import type { PropertyFilters } from "./property-filters";

const areas = [
  ["Vepagunta","వేపగుంట"], ["Pendurthi","పెందుర్తి"], ["Madhurawada","మధురవాడ"],
  ["Rushikonda","రుషికొండ"], ["Gajuwaka","గాజువాక"], ["MVP Colony","ఎంవీపీ కాలనీ"],
  ["Kommadi","కొమ్మాది"], ["Madhavadhara","మాధవధార"], ["Akkayyapalem","అక్కయ్యపాలెం"],
  ["Sujatha Nagar","సుజాత నగర్"], ["Duvvada","దువ్వాడ"], ["Yendada","ఎండాడ"],
  ["Simhachalam","సింహాచలం"], ["Bheemili","భీమిలి"], ["Kurmannapalem","కూర్మన్నపాలెం"],
];

export function vizagSearch(message: string, previous: PropertyFilters = {}): PropertyFilters | null {
  const q = message.toLowerCase().replaceAll(",", "").trim();
  if (/^(show )?all( properties| listings| homes)?[.!]?$/.test(q)) return {};
  if (/\b(between|or|except|excluding|without|rent|rental|not)\b/.test(q)) return null;
  const found: PropertyFilters = {};
  const places = areas.filter(([name, local]) => q.includes(name.toLowerCase()) || q.includes(local));
  if (places.length > 1) return null;
  if (places.length) found.location = places[0][0];
  const beds = q.match(/\b(\d{1,2})\s*(?:bhk|bedrooms?|బీహెచ్‌కే)/);
  if (beds) found.bedrooms = beds[1];
  if (/\b(flats?|apartments?)\b|ఫ్లాట్/.test(q)) found.property_type = "flat";
  else if (/\bplots?\b|ప్లాట్/.test(q)) found.property_type = "plot";
  else if (/\bhouses?\b|ఇల్లు/.test(q)) found.property_type = "independent_house";
  const facing = q.match(/\b((?:north|south)[ -]?(?:east|west)|north|south|west|east)\b/);
  if (facing) found.facing = facing[1].replace(/[ -]/g, "");
  const amounts = [...q.matchAll(/\b(\d+(?:\.\d+)?)\s*(lakhs?\b|lacs?\b|l\b|crores?\b|cr\b|లక్షలు|లక్షల|కోట్లు|కోటి)/g)];
  if (amounts.length > 1) return null;
  if (amounts.length) {
    const [,amount, unit] = amounts[0];
    const value = Math.round(Number(amount) * (/^(cr|కో)/.test(unit) ? 10000000 : 100000));
    if (!Number.isSafeInteger(value) || value < 1) return null;
    found[/\b(above|over|minimum|at least)\b|పైన/.test(q) ? "min_price" : "max_price"] = String(value);
  }
  if (!Object.keys(found).length) return null;
  const filters = { ...previous, ...found };
  if (found.property_type === "plot") delete filters.bedrooms;
  else if (found.bedrooms && filters.property_type === "plot") delete filters.property_type;
  return filters;
}
