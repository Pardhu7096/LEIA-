"""Shared Digital Studio eligibility checks (worker claim, worker commit, review API).

Every function takes an open cursor (dict rows), only reads, and returns ``None``
when the check passes or a short user-facing reason when it does not.
"""

from __future__ import annotations


def listing_problem(cursor, property_id, property_version) -> str | None:
    """The listing must still exist, be approved and available, and be at this version."""
    row = cursor.execute(
        "SELECT status, availability, version FROM public.properties WHERE id = %s;", (property_id,),
    ).fetchone()
    if row is None:
        return "Listing no longer exists"
    if row["status"] != "approved" or row["availability"] != "available":
        return "Listing is no longer approved and available"
    if row["version"] != property_version:
        return "Listing changed after approval"
    return None


def snapshot_media(snapshot: dict) -> tuple[list[str], list[str]]:
    media = (snapshot or {}).get("media") or []
    stills = [str(m["id"]) for m in media if m.get("kind") in ("cover", "photo")]
    walks = [str(m["id"]) for m in media if m.get("kind") == "walkthrough"]
    return stills, walks


def media_problem(cursor, property_id, snapshot: dict) -> str | None:
    """The approved snapshot must name usable media, and all of it must still exist for this listing."""
    stills, walks = snapshot_media(snapshot)
    if not stills and not walks:
        return "Approved listing has no photos or walkthrough; add media, resubmit and re-approve"
    if stills:
        found = cursor.execute(
            "SELECT count(*) AS n FROM public.property_media WHERE property_id = %s AND id = ANY(%s::uuid[]);",
            (property_id, stills)).fetchone()["n"]
        if found != len(set(stills)):
            return "Listing photos used in this reel were removed."
    if walks:
        found = cursor.execute(
            "SELECT count(*) AS n FROM public.studio_walkthroughs WHERE property_id = %s AND id = ANY(%s::uuid[]);",
            (property_id, walks)).fetchone()["n"]
        if found != len(set(walks)):
            return "The walkthrough used in this reel was replaced or removed."
    return None


def phone_problem(cursor, property_id, snapshot: dict) -> str | None:
    """A phone shown in the reel must still be the listing agent's verified phone."""
    shown = ((snapshot or {}).get("agent") or {}).get("phone")
    if not shown:
        return None
    row = cursor.execute(
        """SELECT u.studio_phone FROM public.properties AS p
           LEFT JOIN public.users AS u ON u.id = p.created_by WHERE p.id = %s;""", (property_id,)).fetchone()
    if row is None or row["studio_phone"] != shown:
        return "The agent's verified phone changed. Regenerate the reel."
    return None
