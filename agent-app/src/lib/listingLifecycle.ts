// Admin "Reopen for edits": an approved listing goes back to draft so its
// media, facts or price can change, then returns through submit and approval.

export const REOPEN_REASON_MIN = 3;
export const REOPEN_REASON_MAX = 500;

export const REOPEN_WARNING =
  "Reopening removes this listing from customer search, AI recommendations, the customer app " +
  "and the website until an admin approves it again. Its photos, walkthrough, 360° tours, " +
  "listing facts, owner details and enquiries are kept. Marketing reels for the current " +
  "version are cancelled.";

type Listing = { id: string; status: string; version: number };

export function canReopen(role: string, property: Pick<Listing, "status">): boolean {
  return role === "admin" && property.status === "approved";
}

export function normalizeReason(text: string): string {
  return text.trim().split(/\s+/).filter(Boolean).join(" ");
}

function checkedReason(reason: string, example: string): string {
  const clean = normalizeReason(reason);
  if (clean.length < REOPEN_REASON_MIN)
    throw new Error(`Give a short reason, for example “${example}”.`);
  if (clean.length > REOPEN_REASON_MAX)
    throw new Error(`Keep the reason under ${REOPEN_REASON_MAX} characters.`);
  return clean;
}

function postJson(path: string, body: unknown) {
  return {
    path,
    init: { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
  };
}

export function reopenRequest(property: Pick<Listing, "id" | "version">, reason: string) {
  const clean = checkedReason(reason, "Add new photos and walkthrough");
  return postJson(`/staff/properties/${encodeURIComponent(property.id)}/reopen`,
    { version: property.version, reason: clean });
}

// Admin "Return to draft" (migration 021): a submitted listing goes back to its agent.
export const RETURN_NOTE =
  "The agent who created this listing sees your reason, corrects the draft and submits it again. " +
  "Nothing is published and nothing is deleted.";

export function returnRequest(property: Pick<Listing, "id" | "version">, reason: string) {
  const clean = checkedReason(reason, "Price does not match the owner document");
  return postJson(`/staff/properties/${encodeURIComponent(property.id)}/return-to-draft`,
    { version: property.version, reason: clean });
}

// Availability (migration 018). A listing is one sellable unit, so availability is per listing.
export type Availability = "available" | "sold" | "withdrawn";

export type AvailabilityAction = { target: Availability; label: string; warning: string };

const HIDDEN =
  "It disappears at once from customer search, AI recommendations, the customer app and the website, " +
  "and its pending marketing reels are cancelled. Photos, facts, owner details and enquiries are kept.";

export function availabilityActions(
  role: string,
  property: Pick<Listing, "status"> & { availability: string },
): AvailabilityAction[] {
  if (role !== "admin" || !["approved", "draft"].includes(property.status)) return [];
  if (property.availability === "available") {
    return [
      { target: "sold", label: "Mark sold", warning: `Mark this unit as sold? ${HIDDEN}` },
      { target: "withdrawn", label: "Withdraw", warning: `Withdraw this unit from sale? ${HIDDEN}` },
    ];
  }
  return [{
    target: "available",
    label: "Relist as available",
    warning: property.status === "approved"
      ? "Relisting shows this approved listing to customers again and queues a fresh marketing reel for review."
      : "The draft can be submitted for review again. Customers see it only after approval.",
  }];
}

export function availabilityRequest(
  property: Pick<Listing, "id" | "version">,
  target: Availability,
  reason: string,
) {
  const clean = checkedReason(reason, target === "available" ? "Sale fell through" : "Owner confirmed the sale");
  return postJson(`/staff/properties/${encodeURIComponent(property.id)}/availability`,
    { version: property.version, availability: target, reason: clean });
}
