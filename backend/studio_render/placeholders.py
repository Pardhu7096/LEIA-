"""Clearly labelled TEST assets for internal pipeline runs. Never for publication.

Creates a fictional listing snapshot, placeholder photos, a placeholder
walkthrough and a placeholder logo, plus a TEST_PLACEHOLDER marker file. The
renderer burns a red "NOT FOR PUBLICATION" banner into any reel made from a
folder that contains the marker, and QC marks it unpublishable.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import tools

MARKER = "TEST_PLACEHOLDER"
IDS = {
    "cover": "11111111-1111-4111-8111-111111111111",
    "photo1": "22222222-2222-4222-8222-222222222222",
    "photo2": "33333333-3333-4333-8333-333333333333",
    "walkthrough": "44444444-4444-4444-8444-444444444444",
}

SNAPSHOT = {
    "schema": 1,
    "_test_fixture": "FICTIONAL LISTING FOR PIPELINE TESTS. NOT A REAL PROPERTY.",
    "property_id": "00000000-0000-4000-8000-0000000000aa",
    "property_version": 4,
    "approved_at": "2026-11-28T10:00:00+05:30",
    "property": {
        "title": "TEST Studio Residency",
        "property_type": "flat",
        "price": 6500000,
        "bedrooms": 2,
        "bathrooms": 2,
        "area_sqft": 1180,
        "locality": "Madhurawada",
        "city": "Visakhapatnam",
        "facing": "east",
        "car_parking_spaces": 1,
        "parking_source": "observed",
        "project_source": "observed",
        "construction_status": "ready_to_move",
        "gated_community": "yes",
        "lift": "yes",
        "amenities": ["gym"],
        "security": "guard_and_cctv",
        "builder_name": None,
        "rera_number": None,
        "rera_verified": False,
    },
    "agent": {"id": "00000000-0000-4000-8000-0000000000bb", "name": "TEST Agent",
              "phone": "+919876543210", "phone_verified_at": "2026-11-28T09:00:00+05:30"},
    "media": [
        {"id": IDS["cover"], "kind": "cover", "room": None, "is_gallery_cover": False},
        {"id": IDS["photo1"], "kind": "photo", "room": "Living", "is_gallery_cover": True},
        {"id": IDS["photo2"], "kind": "photo", "room": "Kitchen", "is_gallery_cover": False},
        {"id": IDS["walkthrough"], "kind": "walkthrough"},
    ],
}


def _font(size):
    for name in ("arialbd.ttf", "DejaVuSans-Bold.ttf", "NotoSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _photo(path: Path, label: str, seed: int) -> None:
    rng = random.Random(seed)
    image = Image.new("RGB", (1600, 2400), (40 + seed * 20, 70, 90))
    draw = ImageDraw.Draw(image)
    for _ in range(260):  # texture so pans register as motion
        x, y = rng.randrange(1600), rng.randrange(2400)
        size = rng.randrange(30, 220)
        colour = tuple(rng.randrange(60, 230) for _ in range(3))
        draw.rectangle([x, y, x + size, y + size // 2], fill=colour)
    draw.rectangle([0, 1050, 1600, 1350], fill=(180, 0, 0))
    draw.text((800, 1200), f"TEST PLACEHOLDER · {label}", font=_font(90), fill="white", anchor="mm")
    image.save(path, quality=90)


def _logo(path: Path) -> None:
    image = Image.new("RGBA", (800, 300), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([0, 0, 799, 299], radius=60, fill=(5, 150, 105, 255))
    draw.text((400, 120), "LEIA", font=_font(150), fill="white", anchor="mm")
    draw.text((400, 245), "TEST LOGO · NOT OFFICIAL", font=_font(44), fill=(255, 235, 235), anchor="mm")
    image.save(path)


def create(directory: Path) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / MARKER).write_text("Placeholder assets. Never publish anything rendered from here.\n",
                                    encoding="utf-8")
    _photo(directory / f"{IDS['cover']}.jpg", "COVER", 1)
    _photo(directory / f"{IDS['photo1']}.jpg", "LIVING", 2)
    _photo(directory / f"{IDS['photo2']}.jpg", "KITCHEN", 3)
    # Moving test pattern stands in for phone walkthrough footage (portrait, 20 s).
    tools.ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=20",
                  "-vf", "drawbox=x=0:y=860:w=iw:h=200:color=red@0.8:t=fill",
                  "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                  str(directory / f"{IDS['walkthrough']}.mp4")])
    _logo(directory / "test-logo-NOT-OFFICIAL.png")
    snapshot_path = directory / "test-snapshot.json"
    snapshot_path.write_text(json.dumps(SNAPSHOT, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"media_dir": str(directory), "snapshot": str(snapshot_path),
            "logo": str(directory / "test-logo-NOT-OFFICIAL.png")}


def is_placeholder(*paths: Path) -> bool:
    for path in paths:
        path = Path(path)
        folder = path if path.is_dir() else path.parent
        if (folder / MARKER).exists() or "NOT-OFFICIAL" in path.name.upper():
            return True
    return False
