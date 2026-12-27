import asyncio
import re
import time
from contextlib import contextmanager
from io import BytesIO
from threading import BoundedSemaphore
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from PIL import Image, ImageOps, UnidentifiedImageError

from auth import require_staff
from database import get_connection

router = APIRouter(tags=["Property media"])
MediaKind = Literal["cover", "panorama"]
Version = Annotated[int, Query(ge=1, le=2147483647)]
LIMITS = {"cover": 5 * 1024 * 1024, "panorama": 12 * 1024 * 1024}
GALLERY_LIMIT = 60
NO_CACHE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


# A 34-megapixel image needs about 136 MB once decoded and the API container has 512 MB, so one
# image is decoded at a time. Only a few uploads may hold their compressed bytes in memory; others
# wait before their bytes are read, and are asked to retry if their turn does not come.
DECODE_WAIT_SECONDS = 30
UPLOAD_WAIT_SECONDS = 20
decode_slot = BoundedSemaphore(1)
upload_slots = BoundedSemaphore(4)
MAX_PIXELS = 34_000_000
# WebP decoding keeps about four full-size copies (some 15 bytes a pixel), so a single WebP near
# MAX_PIXELS would exceed the container's memory by itself.
MAX_WEBP_PIXELS = 17_000_000
ROTATED = {5, 6, 7, 8}  # EXIF orientations that swap width and height


def busy():
    return HTTPException(503, "LEIA is processing other photos. Try again in a few seconds.",
                         headers={**NO_CACHE, "Retry-After": "5"})


@contextmanager
def held(slot, timeout):
    if not slot.acquire(timeout=timeout):
        raise busy()
    try:
        yield
    finally:
        slot.release()


def prepare_image(data, kind):
    """Decode and re-encode a single still image without uploaded metadata."""
    with held(decode_slot, DECODE_WAIT_SECONDS):
        return decode_image(data, kind)


def opaque_thumbnail(image, box):
    """Shrink one colour at a time, ignoring transparency, instead of copying the full-size image."""
    colours = []
    for index in range(3):
        colour = image.getchannel(index)
        colour.thumbnail(box)
        colours.append(colour)
    small = Image.merge("RGB", colours)
    small.getexif().update(image.getexif())  # the orientation still has to be applied
    return small


def decode_image(data, kind):
    try:
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
            pixels = image.width * image.height
            if pixels > MAX_PIXELS:
                raise HTTPException(422, "Image resolution is too large.")
            if image.format == "WEBP" and pixels > MAX_WEBP_PIXELS:
                raise HTTPException(422, "This WebP image is too large. Save it as JPEG and upload it again.")
            if getattr(image, "is_animated", False):
                raise HTTPException(422, "Choose a still image.")
            rotated = image.getexif().get(0x0112) in ROTATED
            width, height = (image.height, image.width) if rotated else image.size
            box = (1600, 1600)
            if kind == "panorama":
                if width != height * 2 or width < 1024:
                    raise HTTPException(422, "Use a 2:1 equirectangular panorama at least 1024 pixels wide.")
                box = (2048, 4096) if rotated else (4096, 2048)
            if image.mode == "RGBA":
                image = opaque_thumbnail(image, box)
            elif image.mode not in ("RGB", "L", "CMYK"):
                image = image.convert("RGB")
            # Shrink before any other step, so no later step copies the full-size image. For JPEG
            # this also decodes at reduced scale, never below twice the final size.
            image.thumbnail(box)
            ImageOps.exif_transpose(image, in_place=True)
            if image.mode != "RGB":
                image = image.convert("RGB")
            output = BytesIO()
            image.save(output, format="JPEG", quality=88)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        raise HTTPException(422, "Choose a valid JPEG, PNG or WebP image.") from None
    if output.tell() > LIMITS[kind]:
        raise HTTPException(413, "The processed image is too large.")
    return output.getvalue()


def lock_draft(cursor, property_id, version, user):
    row = cursor.execute(
        """SELECT status, version FROM public.properties
           WHERE id = %s AND (created_by = %s OR %s = 'admin') FOR UPDATE;""",
        (property_id, user["id"], user["role"]),
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Property not found.")
    if row["status"] != "draft" or row["version"] != version:
        raise HTTPException(409, "This listing changed. Refresh the list and open the current draft.")


def bump_version(cursor, property_id):
    return cursor.execute(
        """UPDATE public.properties SET version = version + 1,
           updated_at = clock_timestamp() WHERE id = %s RETURNING version;""",
        (property_id,),
    ).fetchone()["version"]


def change_media(property_id, kind, version, user, content):
    with get_connection() as connection, connection.cursor() as cursor:
        lock_draft(cursor, property_id, version, user)
        media_id = None
        if content is None:
            cursor.execute(
                "DELETE FROM public.property_media WHERE property_id = %s AND kind = %s RETURNING id;",
                (property_id, kind),
            )
            if cursor.fetchone() is None:
                raise HTTPException(404, "Media not found.")
        else:
            media_id = uuid4()
            cursor.execute(
                """INSERT INTO public.property_media (id, property_id, kind, content)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (property_id, kind) WHERE kind IN ('cover', 'panorama') DO UPDATE
                   SET id = EXCLUDED.id, content = EXCLUDED.content;""",
                (media_id, property_id, kind, content),
            )
        return {"id": media_id, "version": bump_version(cursor, property_id)}


async def read_image(request, kind):
    deadline = time.monotonic() + UPLOAD_WAIT_SECONDS
    while not upload_slots.acquire(blocking=False):
        if time.monotonic() >= deadline:
            raise busy()
        await asyncio.sleep(0.1)
    try:
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > LIMITS[kind]:
                raise HTTPException(413, "The image exceeds the upload size limit.")
            data.extend(chunk)
        return await run_in_threadpool(prepare_image, data, kind)
    finally:
        upload_slots.release()


@router.put("/staff/properties/{property_id}/media/{kind}")
async def upload_media(
    property_id: UUID, kind: MediaKind, version: Version, request: Request,
    response: Response, user=Depends(require_staff),
):
    content = await read_image(request, kind)
    response.headers.update(NO_CACHE)
    return await run_in_threadpool(change_media, property_id, kind, version, user, content)


@router.delete("/staff/properties/{property_id}/media/{kind}")
def remove_media(
    property_id: UUID, kind: MediaKind, version: Version, response: Response,
    user=Depends(require_staff),
):
    response.headers.update(NO_CACHE)
    return change_media(property_id, kind, version, user, None)


@router.get("/staff/properties/{property_id}/media/{kind}")
def staff_media(property_id: UUID, kind: MediaKind, user=Depends(require_staff)):
    with get_connection() as connection:
        row = connection.execute(
            """SELECT m.content FROM public.property_media AS m
               JOIN public.properties AS p ON p.id = m.property_id
               WHERE p.id = %s AND m.kind = %s AND (p.created_by = %s OR %s = 'admin');""",
            (property_id, kind, user["id"], user["role"]),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Media not found.", headers=NO_CACHE)
    return Response(row["content"], media_type="image/jpeg", headers=NO_CACHE)


@router.get("/property-media/{media_id}")
def public_media(media_id: UUID):
    with get_connection() as connection:
        row = connection.execute(
            """SELECT m.content FROM public.property_media AS m
               JOIN public.properties AS p ON p.id = m.property_id
               WHERE m.id = %s AND p.status = 'approved' AND p.availability = 'available';""",
            (media_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Media not found.", headers=NO_CACHE)
    return Response(row["content"], media_type="image/jpeg", headers=NO_CACHE)


@router.get("/property-media/{media_id}/tour", response_class=HTMLResponse)
def property_tour(media_id: UUID):
    with get_connection() as connection:
        row = connection.execute(
            """SELECT 1 FROM public.property_media AS m
               JOIN public.properties AS p ON p.id = m.property_id
               WHERE m.id = %s AND m.kind IN ('panorama', 'panorama_room')
                 AND p.status = 'approved' AND p.availability = 'available';""",
            (media_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Tour not found.", headers=NO_CACHE)
    # The only interpolated value has already been parsed as a UUID.
    return HTMLResponse(
        f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LEIA property tour</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/pannellum@2.5.7/build/pannellum.css">
<style>body {{margin:0}} #tour {{height:100dvh}}</style>
<div id="tour" aria-label="360-degree property tour">Loading property tour…</div>
<script src="https://cdn.jsdelivr.net/npm/pannellum@2.5.7/build/pannellum.js"></script>
<script>
  if (window.pannellum) {{
    document.getElementById('tour').textContent = '';
    pannellum.viewer('tour', {{
      type: 'equirectangular', panorama: '../{media_id}', autoLoad: true
    }});
  }} else {{
    document.getElementById('tour').textContent = 'The tour viewer could not load. Please try again.';
  }}
</script>
</html>""",
        headers={
            **NO_CACHE,
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": (
                "default-src 'none'; script-src https://cdn.jsdelivr.net 'unsafe-inline'; "
                "style-src https://cdn.jsdelivr.net 'unsafe-inline'; img-src 'self' data: blob:; "
                "connect-src 'self'; base-uri 'none'; form-action 'none'"
            ),
        },
    )


def gallery_entries(property_id, user=None):
    with get_connection() as connection:
        if user is None:
            allowed = connection.execute(
                """SELECT 1 FROM public.properties
                   WHERE id = %s AND status = 'approved' AND availability = 'available'
                   FOR SHARE;""",
                (property_id,),
            ).fetchone()
        else:
            allowed = connection.execute(
                "SELECT 1 FROM public.properties WHERE id = %s AND (created_by = %s OR %s = 'admin');",
                (property_id, user["id"], user["role"]),
            ).fetchone()
        if allowed is None:
            raise HTTPException(404, "Property not found.", headers=NO_CACHE)
        photos = connection.execute(
            """SELECT id, room, is_gallery_cover FROM public.property_media
               WHERE property_id = %s AND kind = 'photo' ORDER BY uploaded_at, id;""",
            (property_id,),
        ).fetchall()
    return photos


def room_order(item):
    """Natural, case-insensitive order: Bedroom 1, bedroom 2, Bedroom 10, Hall."""
    parts = re.split(r"([0-9]+)", item["room"].casefold())
    return [(0, int(part), "") if index % 2 else (1, 0, part) for index, part in enumerate(parts)], str(item["id"])


@router.get("/properties/{property_id}/panoramas")
def public_room_panoramas(property_id: UUID, response: Response, include_whole_home: bool = False):
    response.headers.update(NO_CACHE)
    with get_connection() as connection:
        photos = connection.execute(
            """SELECT m.id, m.kind,
                      CASE WHEN m.kind = 'panorama' THEN 'Whole Home' ELSE m.room END AS room
               FROM public.property_media AS m
               JOIN public.properties AS p ON p.id = m.property_id
               WHERE p.id = %s AND p.status = 'approved' AND p.availability = 'available'
                 AND (m.kind = 'panorama_room' OR (%s AND m.kind = 'panorama'));""",
            (property_id, include_whole_home),
        ).fetchall()
    photos.sort(key=lambda item: (item["kind"] != "panorama", room_order(item)))
    return [{"id": item["id"], "room": item["room"], "tour": f"/property-media/{item['id']}/tour"} for item in photos]


@router.get("/staff/properties/{property_id}/panoramas")
def staff_room_panoramas(property_id: UUID, response: Response, user=Depends(require_staff)):
    response.headers.update(NO_CACHE)
    with get_connection() as connection:
        allowed = connection.execute(
            "SELECT 1 FROM public.properties WHERE id = %s AND (created_by = %s OR %s = 'admin');",
            (property_id, user["id"], user["role"]),
        ).fetchone()
        if allowed is None:
            raise HTTPException(404, "Property not found.")
        photos = connection.execute(
            "SELECT id, room FROM public.property_media WHERE property_id = %s AND kind = 'panorama_room' ORDER BY room, id;",
            (property_id,),
        ).fetchall()
    photos.sort(key=room_order)
    return photos


# ":path" because room names may contain a slash ("Hall / Living room"): the server decodes %2F
# before routing. Installed Agent CRM apps already send the name this way.
@router.put("/staff/properties/{property_id}/panoramas/{room:path}")
async def upload_room_panorama(property_id: UUID, room: str, version: Version, request: Request,
                               response: Response, user=Depends(require_staff)):
    room = " ".join(room.split())
    if not 1 <= len(room) <= 60:
        raise HTTPException(422, "Room name must contain 1 to 60 characters.")
    content = await read_image(request, "panorama")
    response.headers.update(NO_CACHE)
    def save():
        with get_connection() as connection, connection.cursor() as cursor:
            lock_draft(cursor, property_id, version, user)
            old = cursor.execute(
                "SELECT id FROM public.property_media WHERE property_id = %s AND kind = 'panorama_room' AND lower(room) = lower(%s) FOR UPDATE;",
                (property_id, room),
            ).fetchone()
            if old:
                # Replace the image only: the room keeps the name it was first saved with.
                cursor.execute("UPDATE public.property_media SET content = %s WHERE id = %s;",
                               (content, old["id"]))
                media_id = old["id"]
            else:
                media_id = uuid4()
                cursor.execute(
                    "INSERT INTO public.property_media(id, property_id, kind, room, content) VALUES (%s, %s, 'panorama_room', %s, %s);",
                    (media_id, property_id, room, content),
                )
            return {"id": media_id, "version": bump_version(cursor, property_id)}
    return await run_in_threadpool(save)


@router.delete("/staff/properties/{property_id}/panoramas/{room:path}")
def delete_room_panorama(property_id: UUID, room: str, version: Version, response: Response,
                         user=Depends(require_staff)):
    response.headers.update(NO_CACHE)
    with get_connection() as connection, connection.cursor() as cursor:
        lock_draft(cursor, property_id, version, user)
        deleted = cursor.execute(
            "DELETE FROM public.property_media WHERE property_id = %s AND kind = 'panorama_room' AND lower(room) = lower(%s) RETURNING id;",
            (property_id, room),
        ).fetchone()
        if deleted is None:
            raise HTTPException(404, "Room panorama not found.")
        return {"version": bump_version(cursor, property_id)}


@router.get("/properties/{property_id}/gallery")
def public_gallery(property_id: UUID, response: Response):
    response.headers.update(NO_CACHE)
    return [
        {"id": photo["id"], "room": photo["room"], "image": f"/property-media/{photo['id']}"}
        for photo in gallery_entries(property_id)
    ]


@router.get("/staff/properties/{property_id}/gallery")
def staff_gallery(property_id: UUID, response: Response, user=Depends(require_staff)):
    response.headers.update(NO_CACHE)
    return gallery_entries(property_id, user)


@router.get("/staff/properties/{property_id}/gallery/{photo_id}")
def staff_gallery_photo(property_id: UUID, photo_id: UUID, user=Depends(require_staff)):
    with get_connection() as connection:
        row = connection.execute(
            """SELECT m.content FROM public.property_media AS m
               JOIN public.properties AS p ON p.id = m.property_id
               WHERE p.id = %s AND m.id = %s AND m.kind = 'photo'
                 AND (p.created_by = %s OR %s = 'admin');""",
            (property_id, photo_id, user["id"], user["role"]),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Photo not found.", headers=NO_CACHE)
    return Response(row["content"], media_type="image/jpeg", headers=NO_CACHE)


def add_gallery_photo(property_id, room, version, user, content):
    with get_connection() as connection, connection.cursor() as cursor:
        lock_draft(cursor, property_id, version, user)
        photos = cursor.execute(
            "SELECT room, is_gallery_cover FROM public.property_media WHERE property_id = %s AND kind = 'photo';",
            (property_id,),
        ).fetchall()
        if len(photos) >= GALLERY_LIMIT:
            raise HTTPException(422, f"Each property can have up to {GALLERY_LIMIT} gallery photos.")
        room = next((photo["room"] for photo in photos if photo["room"].casefold() == room.casefold()), room)
        photo_id = uuid4()
        cursor.execute(
            """INSERT INTO public.property_media (id, property_id, kind, room, content, is_gallery_cover)
               VALUES (%s, %s, 'photo', %s, %s, %s);""",
            (photo_id, property_id, room, content, not photos),
        )
        return {"id": photo_id, "version": bump_version(cursor, property_id)}


@router.post("/staff/properties/{property_id}/gallery", status_code=201)
async def upload_gallery_photo(
    property_id: UUID, room: Annotated[str, Query(max_length=60)], version: Version,
    request: Request, response: Response, user=Depends(require_staff),
):
    room = " ".join(room.split())
    if not room:
        raise HTTPException(422, "Enter a room or area name.")
    content = await read_image(request, "cover")
    response.headers.update(NO_CACHE)
    return await run_in_threadpool(add_gallery_photo, property_id, room, version, user, content)


@router.put("/staff/properties/{property_id}/gallery/{photo_id}/cover")
def set_gallery_cover(property_id: UUID, photo_id: UUID, version: Version, user=Depends(require_staff)):
    with get_connection() as connection, connection.cursor() as cursor:
        lock_draft(cursor, property_id, version, user)
        cursor.execute(
            "UPDATE public.property_media SET is_gallery_cover = FALSE WHERE property_id = %s AND is_gallery_cover;",
            (property_id,),
        )
        cursor.execute(
            """UPDATE public.property_media SET is_gallery_cover = TRUE
               WHERE property_id = %s AND id = %s AND kind = 'photo';""",
            (property_id, photo_id),
        )
        if not cursor.rowcount:
            raise HTTPException(404, "Photo not found.")
        return {"version": bump_version(cursor, property_id)}


@router.delete("/staff/properties/{property_id}/gallery/{photo_id}")
def remove_gallery_photo(property_id: UUID, photo_id: UUID, version: Version, user=Depends(require_staff)):
    with get_connection() as connection, connection.cursor() as cursor:
        lock_draft(cursor, property_id, version, user)
        removed = cursor.execute(
            """DELETE FROM public.property_media WHERE property_id = %s AND id = %s
               AND kind = 'photo' RETURNING is_gallery_cover;""",
            (property_id, photo_id),
        ).fetchone()
        if removed is None:
            raise HTTPException(404, "Photo not found.")
        if removed["is_gallery_cover"]:
            cursor.execute(
                """UPDATE public.property_media SET is_gallery_cover = TRUE WHERE id = (
                       SELECT id FROM public.property_media WHERE property_id = %s AND kind = 'photo'
                       ORDER BY uploaded_at, id LIMIT 1
                   );""",
                (property_id,),
            )
        return {"version": bump_version(cursor, property_id)}
