"""Capture-Convince-Convert reel script built only from verified snapshot facts.

Every line comes from a fixed Telugu-English template. A line is included only
when all of its facts are present (and, for project and parking facts, recorded
from observation or documents). ``validate`` then rejects any number in the
script that cannot be traced back to the snapshot, and any banned superlative.

The Telugu text is what the narrator says and what the Telugu caption shows;
``speech_text`` only adapts symbols (₹, BHK, phone digits) for the voice engine.
LEIA is always written and spoken as లేయా in Telugu.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation

BRAND_TE = "లేయా"
BRAND_EN = "LEIA"
VERIFIED_SOURCES = {"observed", "document_checked"}
MAX_HIGHLIGHTS = 3

TYPE_TE = {"flat": "ఫ్లాట్", "independent_house": "ఇండిపెండెంట్ హౌస్", "plot": "ప్లాట్"}
TYPE_EN = {"flat": "flat", "independent_house": "independent house", "plot": "plot"}
# Andhra real-estate speech uses the English direction words.
FACING_TE = {
    "north": "నార్త్", "northeast": "నార్త్-ఈస్ట్", "east": "ఈస్ట్", "southeast": "సౌత్-ఈస్ట్",
    "south": "సౌత్", "southwest": "సౌత్-వెస్ట్", "west": "వెస్ట్", "northwest": "నార్త్-వెస్ట్",
}
FACING_EN = {
    "north": "North", "northeast": "North-East", "east": "East", "southeast": "South-East",
    "south": "South", "southwest": "South-West", "west": "West", "northwest": "North-West",
}
AMENITY = {
    "gym": ("జిమ్", "Gym"),
    "pool": ("స్విమ్మింగ్ పూల్", "Swimming pool"),
    "clubhouse": ("క్లబ్ హౌస్", "Clubhouse"),
    "garden": ("గార్డెన్", "Garden"),
    "play_area": ("పిల్లల ప్లే ఏరియా", "Children's play area"),
    "community_hall": ("కమ్యూనిటీ హాల్", "Community hall"),
}
SECURITY = {
    "guard": ("సెక్యూరిటీ గార్డ్", "Security guard"),
    "cctv": ("CCTV", "CCTV"),
    "guard_and_cctv": ("సెక్యూరిటీ గార్డ్, CCTV", "Security guard & CCTV"),
}
# Claims the templates must never make (they are not facts in the snapshot).
BANNED = re.compile(
    r"\b(best|luxur\w*|cheapest|lowest|guarantee\w*|premium|world[- ]class|"
    r"no\.?\s*1|number one|hurry|limited)\b",
    re.IGNORECASE,
)


class ScriptError(ValueError):
    pass


@dataclass
class Line:
    id: str
    section: str  # capture | convince | convert
    te: str  # narration and Telugu caption
    en: str  # English caption
    visual: str  # cover | media | endcard
    optional: bool = False
    facts: list[str] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


@dataclass
class Script:
    property_id: str
    property_version: int
    lines: list[Line]

    def to_dict(self):
        return {
            "property_id": self.property_id,
            "property_version": self.property_version,
            "lines": [line.to_dict() for line in self.lines],
        }

    def without(self, line_id):
        return Script(self.property_id, self.property_version,
                      [line for line in self.lines if line.id != line_id])


# ---------------------------------------------------------------- formatting


def indian_group(number: int) -> str:
    """12345678 -> 1,23,45,678"""
    text = str(abs(int(number)))
    if len(text) > 3:
        head, tail = text[:-3], text[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        text = f"{head},{tail}"
    return ("-" if number < 0 else "") + text


def _short(value: Decimal) -> str | None:
    """Exact value with at most two decimals, else None (never round a price)."""
    if value != value.quantize(Decimal("0.01")):
        return None
    text = f"{value.quantize(Decimal('0.01')):f}".rstrip("0").rstrip(".")
    return text


def format_price(price: int) -> tuple[str, str]:
    """(Telugu, English) price, exact. 6500000 -> ('₹65 లక్షలు', '₹65 lakh')."""
    value = Decimal(int(price))
    if value >= 10_000_000:
        crore = _short(value / Decimal(10_000_000))
        if crore is not None:
            unit_te = "కోటి" if crore == "1" else "కోట్లు"
            return f"₹{crore} {unit_te}", f"₹{crore} crore"
    elif value >= 100_000:
        lakh = _short(value / Decimal(100_000))
        if lakh is not None:
            return f"₹{lakh} లక్షలు", f"₹{lakh} lakh"
    full = f"₹{indian_group(int(price))}"
    return full, full


def format_area(area) -> str:
    try:
        value = Decimal(str(area))
    except (InvalidOperation, ValueError):
        raise ScriptError("Area is not a number.") from None
    if value == value.to_integral_value():
        return indian_group(int(value))
    text = _short(value)
    if text is None:
        raise ScriptError("Area has more than two decimals.")
    whole, _, frac = text.partition(".")
    return f"{indian_group(int(whole))}.{frac}"


def format_phone(phone: str) -> str:
    """+919876543210 -> +91 98765 43210 (Indian mobiles); other numbers unchanged."""
    if re.fullmatch(r"\+91[6-9]\d{9}", phone):
        return f"+91 {phone[3:8]} {phone[8:]}"
    return phone


# ---------------------------------------------------------------- facts


def property_facts(snapshot: dict) -> dict:
    facts = snapshot.get("property") or {}
    if not isinstance(facts, dict):
        raise ScriptError("Snapshot has no property facts.")
    return facts


def _verified(facts: dict, source_field: str) -> bool:
    return facts.get(source_field) in VERIFIED_SOURCES


def highlights(facts: dict) -> list[tuple[str, str, str]]:
    """(fact key, Telugu, English) for verified project and parking facts."""
    items = []
    if _verified(facts, "project_source"):
        if facts.get("construction_status") == "ready_to_move":
            items.append(("construction_status", "రెడీ టు మూవ్", "Ready to move"))
        if facts.get("gated_community") == "yes":
            items.append(("gated_community", "గేటెడ్ కమ్యూనిటీ", "Gated community"))
        if facts.get("lift") == "yes":
            items.append(("lift", "లిఫ్ట్", "Lift"))
        for amenity in facts.get("amenities") or []:
            if amenity in AMENITY:
                items.append((f"amenities.{amenity}", *AMENITY[amenity]))
        if facts.get("security") in SECURITY:
            items.append(("security", *SECURITY[facts["security"]]))
    cars = facts.get("car_parking_spaces")
    if _verified(facts, "parking_source") and isinstance(cars, int) and cars >= 1:
        items.append(("car_parking_spaces", f"{cars} కార్ పార్కింగ్", f"{cars} car parking"))
    return items[:MAX_HIGHLIGHTS]


# ---------------------------------------------------------------- script


def build_script(snapshot: dict) -> Script:
    facts = property_facts(snapshot)
    kind = facts.get("property_type")
    place = (facts.get("locality") or "").strip() or (facts.get("city") or "").strip()
    missing = [
        label for label, ok in (
            ("property type", kind in TYPE_TE),
            ("locality or city", bool(place)),
            ("price", isinstance(facts.get("price"), int) and facts["price"] > 0),
            ("area", facts.get("area_sqft") not in (None, "")),
            ("bedrooms", kind == "plot" or isinstance(facts.get("bedrooms"), int)),
        ) if not ok
    ]
    if missing:
        raise ScriptError("Missing verified facts: " + ", ".join(missing))

    area = format_area(facts["area_sqft"])
    price_te, price_en = format_price(facts["price"])
    lines: list[Line] = []

    if kind == "plot":
        lines.append(Line(
            "capture_hook", "capture",
            f"{place} లో {area} స్క్వేర్ ఫీట్ {TYPE_TE[kind]} కోసం చూస్తున్నారా?",
            f"Looking for a {area} sq.ft {TYPE_EN[kind]} in {place}?",
            "cover", facts=["locality", "area_sqft", "property_type"],
        ))
    else:
        bhk = f"{facts['bedrooms']} BHK"
        lines.append(Line(
            "capture_hook", "capture",
            f"{place} లో {bhk} {TYPE_TE[kind]} కోసం చూస్తున్నారా?",
            f"Looking for a {bhk} {TYPE_EN[kind]} in {place}?",
            "cover", facts=["locality", "bedrooms", "property_type"],
        ))

    facing = facts.get("facing")
    if facing in FACING_TE and kind != "plot":
        lines.append(Line(
            "capture_specs", "capture",
            f"{FACING_TE[facing]} ఫేసింగ్, {area} స్క్వేర్ ఫీట్.",
            f"{FACING_EN[facing]}-facing · {area} sq.ft",
            "media", facts=["facing", "area_sqft"],
        ))
    elif facing in FACING_TE:
        lines.append(Line(
            "capture_specs", "capture", f"{FACING_TE[facing]} ఫేసింగ్ {TYPE_TE[kind]}.",
            f"{FACING_EN[facing]}-facing {TYPE_EN[kind]}", "media", facts=["facing"],
        ))
    elif kind != "plot":
        lines.append(Line(
            "capture_specs", "capture", f"{area} స్క్వేర్ ఫీట్ విస్తీర్ణం.",
            f"{area} sq.ft", "media", facts=["area_sqft"],
        ))

    lines.append(Line(
        "convince_price", "convince", f"ధర {price_te}.", f"Price: {price_en}",
        "media", facts=["price"],
    ))

    items = highlights(facts)
    if items:
        verb = "ఉంది" if len(items) == 1 else "ఉన్నాయి"
        lines.append(Line(
            "convince_highlights", "convince",
            ", ".join(te for _, te, _ in items) + f" {verb}.",
            " · ".join(en for _, _, en in items),
            "media", optional=True, facts=[key for key, _, _ in items],
        ))

    builder = (facts.get("builder_name") or "").strip()
    rera = facts.get("rera_number") if facts.get("rera_verified") is True else None
    if builder or rera:
        te_parts, en_parts, used = [], [], []
        if builder:
            te_parts.append(f"{builder} ప్రాజెక్ట్")
            en_parts.append(f"By {builder}")
            used.append("builder_name")
        if rera:
            te_parts.append(f"RERA నంబర్ {rera}")
            en_parts.append(f"RERA {rera}")
            used.append("rera_number")
        lines.append(Line(
            "convince_trust", "convince", ", ".join(te_parts) + ".", " · ".join(en_parts),
            "media", optional=True, facts=used,
        ))

    lines.append(Line(
        "convert_cta", "convert",
        f"{BRAND_TE} తో ఈరోజే కన్సల్టేషన్ బుక్ చేసుకోండి.",
        f"Book a consultation with {BRAND_EN} today",
        "endcard", facts=[],
    ))
    phone = (snapshot.get("agent") or {}).get("phone")
    if phone and (snapshot.get("agent") or {}).get("phone_verified_at"):
        shown = format_phone(phone)
        lines.append(Line(
            "convert_call", "convert", f"కాల్ చేయండి: {shown}", f"Call {shown}",
            "endcard", optional=True, facts=["agent.phone"],
        ))

    script = Script(str(snapshot.get("property_id", "")), int(snapshot.get("property_version") or 0), lines)
    validate(script, snapshot)
    return script


# ---------------------------------------------------------------- validation

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def allowed_numbers(snapshot: dict) -> set[str]:
    facts = property_facts(snapshot)
    allowed = set()

    def add(text):
        allowed.update(match.replace(",", "") for match in NUMBER.findall(str(text)))

    for key in ("price",):
        if facts.get(key):
            add(" ".join(format_price(facts[key])))
    if facts.get("area_sqft") not in (None, ""):
        add(format_area(facts["area_sqft"]))
    for key in ("bedrooms", "car_parking_spaces", "rera_number"):
        if facts.get(key) is not None:
            add(facts[key])
    for key in ("builder_name", "locality", "city"):
        if facts.get(key):
            add(facts[key])
    phone = (snapshot.get("agent") or {}).get("phone")
    if phone:
        add(format_phone(phone))
    return allowed


def validate(script: Script, snapshot: dict) -> None:
    allowed = allowed_numbers(snapshot)
    problems = []
    for line in script.lines:
        for text in (line.te, line.en):
            for number in NUMBER.findall(text):
                if number.replace(",", "") not in allowed:
                    problems.append(f"{line.id}: number '{number}' is not a verified fact")
            if BANNED.search(text):
                problems.append(f"{line.id}: banned claim '{BANNED.search(text).group(0)}'")
        if "LEIA" in line.te or "Leia" in line.te:
            problems.append(f"{line.id}: write {BRAND_TE} in Telugu text")
        if not line.te.strip() or not line.en.strip():
            problems.append(f"{line.id}: empty text")
    sections = [line.section for line in script.lines]
    if sections[:1] != ["capture"] or "convince" not in sections or sections[-1] != "convert":
        problems.append("script must run capture -> convince -> convert")
    if not any(line.id == "convert_cta" for line in script.lines):
        problems.append("missing Book a consultation call to action")
    if problems:
        raise ScriptError("; ".join(problems))


# ---------------------------------------------------------------- speech

def speech_text(line: Line) -> str:
    """Text for the voice engine: same words as the caption, symbols spelled out.

    Numbers stay as digits; the engine's number normalisation reads them.
    """
    text = line.te
    text = re.sub(r"(\d)\s*BHK", r"\1 బీ హెచ్ కే", text)
    text = text.replace("₹", "")
    text = text.replace("CCTV", "సీసీటీవీ")
    text = text.replace("RERA", "రెరా")

    def digits(match):  # read phone numbers digit by digit
        return " ".join(match.group(0).replace(" ", "").lstrip("+"))

    text = re.sub(r"\+\d[\d ]{9,16}\d", digits, text)
    return re.sub(r"\s+", " ", text).strip()
