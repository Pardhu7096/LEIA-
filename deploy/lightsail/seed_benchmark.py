"""Load deterministic synthetic listings into the isolated CI stack."""

from io import BytesIO
import os
from random import Random
from uuid import UUID

from PIL import Image
from pwdlib import PasswordHash

from database import get_connection


def image(width, height, seed):
    pixels = Random(seed).randbytes(width * height * 3)
    picture = Image.frombytes("RGB", (width, height), pixels)
    result = BytesIO()
    picture.save(result, "JPEG", quality=90)
    return result.getvalue()


photo = image(640, 480, 29)
panorama = image(1600, 800, 53)
synthetic_hash = PasswordHash.recommended().hash("synthetic-ci-password")

with get_connection() as db:
    if (os.getenv("LEIA_SYNTHETIC_CI") != "1"
            or db.execute("SELECT current_database() AS name").fetchone()["name"] != "leia"):
        raise RuntimeError("Unexpected benchmark database")
    if db.execute("SELECT 1 FROM public.users LIMIT 1").fetchone():
        raise RuntimeError("Benchmark database must be empty")
    for index, email, role in ((1, "agent", "agent"), (2, "benchmark", "customer"), (3, "retire", "customer"),
                               (4, "interrupted", "customer")):
        db.execute("INSERT INTO public.users (id, name, email, password_hash, role) VALUES (%s,%s,%s,%s,%s)",
                   (UUID(int=index), "Synthetic CI", f"{email}@example.com", synthetic_hash, role))
    for index in range(24):
        listing = UUID(int=100 + index)
        db.execute("""INSERT INTO public.properties
            (id, created_by, title, property_type, locality, city, price, bedrooms, area_sqft, status, availability)
            VALUES (%s,%s,%s,'flat','Madhurawada','Visakhapatnam',5500000,3,1500,'approved','available')""",
                   (listing, UUID(int=3 if index == 0 else 1), f"Synthetic listing {index + 1}"))
        for item, kind, room, cover, content in ((0, "photo", "Hall", True, photo),
                (1, "photo", "Kitchen", False, photo), (2, "photo", "Bedroom", False, photo),
                (3, "panorama", None, False, panorama)):
            db.execute("""INSERT INTO public.property_media (id, property_id, kind, room, is_gallery_cover, content)
                          VALUES (%s,%s,%s,%s,%s,%s)""",
                       (UUID(int=1000 + 10 * index + item), listing, kind, room, cover, content))
print(f"Seeded 24 synthetic listings; photo={len(photo)} bytes; panorama={len(panorama)} bytes")
