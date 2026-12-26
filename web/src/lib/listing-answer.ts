export type ListingFacts = {
  title: string;
  location: string;
  type: string;
  price: string;
  bedrooms: string;
  area: string;
  facing: string;
  amenities: string[];
  source: string;
};

export function listingAnswer(question: string, home: ListingFacts) {
  const q = question.trim().toLowerCase();
  if (/^(entha|enta|ఎంత)[?!. ]*$/.test(q)) return "Asking price — " + (home.price || "not listed");
  const answers: string[] = [];
  const summary = /\b(summary|overview|details|about this|tell me more)\b|వివరాలు/.test(q);
  function fact(pattern: RegExp, label: string, value: string) {
    if (summary || pattern.test(q)) answers.push(label + " — " + (value || "not listed"));
  }
  fact(/\b(price|cost|amount|budget|rate|dhara|how much)\b|ధర/, "Asking price", home.price);
  fact(/\b(where|location|address|locality|city|ekkada)\b|ఎక్కడ|లొకేషన్/, "Location", home.location);
  fact(/\b(type|flat|apartment|house|plot)\b/, "Property type", home.type);
  fact(/bed\s*rooms?|\d*\s*bhk\b|\brooms?\b|బెడ్|గదులు/, "Bedrooms", home.bedrooms);
  fact(/\b(area|size|sqft|sq|square|big|sft)\b|విస్తీర్ణం/, "Area", home.area);
  fact(/facing|direction|east|west|north|south|ఫేసింగ్|దిశ/, "Facing", home.facing);
  if (summary || /amenit|facilit|gym|pool|garden|park|lift|elevator|hall|club|play area|సౌకర్య/.test(q)) {
    answers.push(home.amenities.length
      ? "Listed amenities — " + home.amenities.join(", ") + ". " + home.source + "."
      : "No amenities are listed for this property.");
  }
  return answers.join("\n") || "I can’t confirm that from this listing. Try asking about the price, location, size, bedrooms, facing or amenities.";
}
