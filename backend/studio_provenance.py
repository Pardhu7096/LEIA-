"""Can a reel made from this listing ever be published? Fail closed.

A reel is publishable only when an admin has confirmed, for this exact approved
listing version, that the property is real, the footage is authentic and the
facts were checked (migration 022). Nothing else can make it publishable: not
the logo, the footage, the voice or the CRM approval.

Data that is recognisably fictional can never be confirmed: pipeline fixtures,
demo or test databases, test words in the listing, reserved e-mail domains and
dummy phone numbers. Recognition is a second barrier, not the main one: fictional
data it does not recognise is still blocked until somebody confirms it.
"""

from __future__ import annotations

import re

NOT_VERIFIED = "listing data is not verified for publication"

# Digits may follow ("demo2"), letters may not ("Democracy Nagar", "Testa Towers", "లేటెస్ట్").
_WORDS = re.compile(
    r"(?<![a-z])(?:test(?:ing)?|demo|dummy|sample|fictional|fictitious|synthetic|placeholder|fake|mock|"
    r"example|lorem ipsum)s?(?![a-z])|(?<![\u0c00-\u0c7f])(?:టెస్ట్|డెమో|కల్పిత)(?![\u0c00-\u0c7f])", re.IGNORECASE)
_JOINED = re.compile(r"(?<![A-Za-z])(?:Test|Demo|Dummy|Sample|Fake|Mock)(?=[A-Z])")  # "TestProperty"
SYNTHETIC_DATABASE = re.compile(r"demo|test|synthetic|sandbox|fixture|preview", re.IGNORECASE)
# Reserved by RFC 2606 and RFC 6761: no real person can have one of these addresses.
_RESERVED_EMAIL = re.compile(
    r"@(?:[^@]*\.)?(?:example\.(?:com|net|org)|(?:[^@.]+\.)*(?:example|test|invalid|localhost))$", re.IGNORECASE)
_DUMMY_PHONES = {"9876543210", "1234567890", "0123456789"}


def _dummy_phone(phone) -> bool:
    digits = re.sub(r"\D", "", str(phone or ""))
    return bool(digits) and (digits[-10:] in _DUMMY_PHONES or len(set(digits[-10:])) == 1)


def synthetic_problem(snapshot: dict) -> str | None:
    """Why this snapshot is recognisably fictional, or None."""
    snapshot = snapshot or {}
    if snapshot.get("_test_fixture"):
        return "fictional test listing"
    facts, agent = snapshot.get("property") or {}, snapshot.get("agent") or {}
    for label, value in (("title", facts.get("title")), ("locality", facts.get("locality")),
                         ("city", facts.get("city")), ("address", facts.get("address")),
                         ("project name", facts.get("project_name")), ("builder name", facts.get("builder_name")),
                         ("agent name", agent.get("name"))):
        if value and (_WORDS.search(str(value)) or _JOINED.search(str(value))):
            return f"fictional or test listing (see its {label})"
    if _dummy_phone(agent.get("phone")):
        return "the agent phone is a dummy number"
    return None


def unconfirmable_problem(cursor, property_id, snapshot: dict) -> str | None:
    """Reasons no admin can override: fictional data, or a demo or test database."""
    if SYNTHETIC_DATABASE.search(cursor.execute("SELECT current_database() AS name;").fetchone()["name"]):
        return "demo or test database"
    problem = synthetic_problem(snapshot)
    if problem:
        return problem
    row = cursor.execute(
        """SELECT u.email FROM public.properties AS p
           LEFT JOIN public.users AS u ON u.id = p.created_by WHERE p.id = %s;""", (property_id,)).fetchone()
    if row is None or not row["email"] or reserved_email(row["email"]):
        return "the listing belongs to a test account"
    return None


def reserved_email(email: str) -> bool:
    return bool(_RESERVED_EMAIL.search(email or ""))


def verification(cursor, property_id, property_version) -> dict | None:
    """The active confirmation for this listing version, made by someone who is still an admin."""
    if cursor.execute("SELECT to_regclass('public.studio_listing_verifications') AS t;").fetchone()["t"] is None:
        return None  # migration 022 not applied yet: nothing is verified
    row = cursor.execute(
        """SELECT v.evidence, v.verified_at, u.name AS verified_by, u.email, u.role
           FROM public.studio_listing_verifications AS v
           JOIN public.users AS u ON u.id = v.verified_by
           WHERE v.property_id = %s AND v.property_version = %s AND v.revoked_at IS NULL;""",
        (property_id, property_version)).fetchone()
    if row is None or row["role"] != "admin" or reserved_email(row["email"]):
        return None
    return {key: row[key] for key in ("evidence", "verified_at", "verified_by")}


def publication_problem(cursor, property_id, property_version, snapshot: dict) -> str | None:
    """None only when a reel from this approved listing version may be published."""
    problem = unconfirmable_problem(cursor, property_id, snapshot)
    if problem:
        return problem
    return None if verification(cursor, property_id, property_version) else NOT_VERIFIED
