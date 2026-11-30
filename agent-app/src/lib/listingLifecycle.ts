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

export function reopenRequest(property: Pick<Listing, "id" | "version">, reason: string) {
  const clean = normalizeReason(reason);
  if (clean.length < REOPEN_REASON_MIN)
    throw new Error("Give a short reason for reopening, for example “Add new photos and walkthrough”.");
  if (clean.length > REOPEN_REASON_MAX)
    throw new Error(`Keep the reason under ${REOPEN_REASON_MAX} characters.`);
  return {
    path: `/staff/properties/${encodeURIComponent(property.id)}/reopen`,
    init: {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version: property.version, reason: clean }),
    },
  };
}
