"""Image uploads: bounded memory, unchanged validation and output. No database needed."""

import asyncio
import os
import re
import subprocess
import sys
import threading
import time
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import property_media as media  # noqa: E402


def encoded(width, height, fmt="JPEG", mode="RGB", orientation=None, color=(30, 110, 80)):
    image = Image.new("RGB", (width, height), color).convert(mode)
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    out = BytesIO()
    image.save(out, fmt, exif=exif)
    return out.getvalue()


def opened(data):
    return Image.open(BytesIO(data))


@pytest.mark.parametrize("width,height,kind,expected", [
    (8192, 4096, "panorama", (4096, 2048)),  # the size that took the site down in the audit
    (5760, 2880, "panorama", (4096, 2048)),
    (1024, 512, "panorama", (1024, 512)),
    (4000, 3000, "cover", (1600, 1200)),
    (3000, 4000, "cover", (1200, 1600)),
    (800, 600, "cover", (800, 600)),
])
def test_output_size_is_unchanged(width, height, kind, expected):
    result = opened(media.prepare_image(encoded(width, height), kind))
    assert (result.format, result.mode, result.size) == ("JPEG", "RGB", expected)


@pytest.mark.parametrize("fmt,mode", [
    ("JPEG", "L"), ("JPEG", "CMYK"), ("PNG", "RGBA"), ("PNG", "P"), ("PNG", "LA"), ("PNG", "1"), ("WEBP", "RGBA"),
])
def test_every_accepted_colour_mode_still_works(fmt, mode):
    result = opened(media.prepare_image(encoded(2000, 1000, fmt, mode), "cover"))
    assert (result.mode, result.size) == ("RGB", (1600, 800))


def test_transparent_pixels_keep_their_colour():
    image = Image.new("RGBA", (2000, 1000), (200, 40, 40, 0))
    out = BytesIO()
    image.save(out, "PNG")
    red, green, blue = opened(media.prepare_image(out.getvalue(), "cover")).getpixel((800, 400))
    assert red > 180 and green < 60 and blue < 60


def test_phone_rotation_is_applied_and_removed():
    image = Image.new("RGB", (2000, 1000), "blue")
    image.paste("red", (0, 0, 1000, 1000))  # left half red; orientation 6 turns it to the top
    exif = Image.Exif()
    exif[0x0112] = 6
    out = BytesIO()
    image.save(out, "JPEG", exif=exif)
    result = opened(media.prepare_image(out.getvalue(), "cover"))
    assert result.size == (800, 1600) and not result.getexif()
    assert result.getpixel((400, 200))[0] > 200 and result.getpixel((400, 1400))[2] > 200


def test_transparent_photo_matches_the_opaque_one_and_is_rotated():
    noise = Image.effect_noise((2000, 1000), 60)
    opaque = Image.merge("RGB", (noise, noise.rotate(180), noise.transpose(Image.Transpose.FLIP_LEFT_RIGHT)))
    transparent = opaque.copy()
    transparent.putalpha(40)
    exif, results = Image.Exif(), []
    exif[0x0112] = 6
    for image in (opaque, transparent):
        out = BytesIO()
        image.save(out, "PNG", exif=exif)
        results.append(opened(media.prepare_image(out.getvalue(), "cover")))
    assert results[0].size == results[1].size == (800, 1600)
    assert results[0].tobytes() == results[1].tobytes()


def test_panorama_ratio_is_checked_after_rotation():
    assert opened(media.prepare_image(encoded(1024, 2048, orientation=6), "panorama")).size == (2048, 1024)
    with pytest.raises(HTTPException) as error:
        media.prepare_image(encoded(2048, 1024, orientation=6), "panorama")
    assert error.value.status_code == 422 and "2:1" in error.value.detail


@pytest.mark.parametrize("data,kind,message", [
    (encoded(1500, 1000), "panorama", "2:1"),
    (encoded(512, 256), "panorama", "1024"),
    (encoded(7000, 5000), "cover", "resolution is too large"),
    (encoded(6000, 4000, "WEBP"), "cover", "Save it as JPEG"),
    (b"<svg/>", "cover", "valid JPEG"),
    (encoded(1200, 900)[:2000], "cover", "valid JPEG"),
])
def test_invalid_images_are_still_refused_and_release_the_slot(data, kind, message):
    with pytest.raises(HTTPException) as error:
        media.prepare_image(data, kind)
    assert error.value.status_code == 422 and message in error.value.detail
    assert media.decode_slot.acquire(blocking=False)
    media.decode_slot.release()


def test_only_one_image_is_decoded_at_a_time(monkeypatch):
    active, peak, guard = 0, 0, threading.Lock()

    def slow(_data, _kind):
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with guard:
            active -= 1
        return b"ok"

    monkeypatch.setattr(media, "decode_image", slow)
    threads = [threading.Thread(target=media.prepare_image, args=(b"", "cover")) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak == 1


def test_a_stuck_decode_gives_a_retry_message(monkeypatch):
    monkeypatch.setattr(media, "DECODE_WAIT_SECONDS", 0.05)
    with media.held(media.decode_slot, 1):
        with pytest.raises(HTTPException) as error:
            media.prepare_image(encoded(800, 600), "cover")
    assert error.value.status_code == 503 and error.value.headers["Retry-After"] == "5"


def test_extra_uploads_wait_their_turn_then_are_refused_and_slots_come_back(monkeypatch):
    app = FastAPI()

    @app.put("/upload")
    async def upload(request: Request):
        return {"bytes": len(await media.read_image(request, "cover"))}

    body = encoded(800, 600)
    with TestClient(app) as http:
        taken = 0
        while media.upload_slots.acquire(blocking=False):
            taken += 1
        try:
            assert taken == 4
            threading.Timer(0.5, media.upload_slots.release).start()
            assert http.put("/upload", content=body).status_code == 200  # waited, then went through
            assert media.upload_slots.acquire(blocking=False)
            monkeypatch.setattr(media, "UPLOAD_WAIT_SECONDS", 0.2)
            refused = http.put("/upload", content=body)
            assert refused.status_code == 503 and "Try again" in refused.json()["detail"]
        finally:
            for _ in range(taken):
                media.upload_slots.release()
        for _ in range(6):  # every outcome gives its slot back
            assert http.put("/upload", content=body).status_code == 200
            assert http.put("/upload", content=b"not an image").status_code == 422
            assert http.put("/upload", content=b"x" * (media.LIMITS["cover"] + 1)).status_code == 413


def test_a_dropped_connection_gives_its_slot_back():
    class Dropped:
        async def stream(self):
            yield b"partial"
            raise ConnectionError

    for _ in range(6):
        with pytest.raises(ConnectionError):
            asyncio.run(media.read_image(Dropped(), "cover"))
    assert media.upload_slots.acquire(blocking=False)
    media.upload_slots.release()


WORKER_THREADS = """
import sys, threading
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from PIL import Image
sys.path.insert(0, sys.argv[1])
import property_media as media

def resident():
    return next(int(line.split()[1]) // 1024 for line in open("/proc/self/status") if line.startswith("VmRSS"))

out = BytesIO()
Image.effect_noise((1024, 512), 60).resize((8192, 4096)).convert("RGB").save(out, "JPEG")
data, together, before = out.getvalue(), threading.Barrier(8), resident()

def upload(_):
    together.wait()  # eight different worker threads, as in the API
    media.prepare_image(data, "panorama")

with ThreadPoolExecutor(8) as pool:
    list(pool.map(upload, range(8)))
    print(resident() - before)
"""


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="measures the API image's Linux allocator")
def test_memory_is_returned_after_each_photo():
    """Decoding one at a time was not enough: every worker thread kept about 100 MB afterwards."""
    dockerfile = Path(__file__).resolve().parents[2] / "deploy/lightsail/api.Dockerfile"
    setting = re.search(r"^ENV (MALLOC_MMAP_THRESHOLD_)=(\d+)$", dockerfile.read_text(), re.M)
    assert setting, "The API image must return large buffers to the system."
    result = subprocess.run([sys.executable, "-c", WORKER_THREADS, str(Path(media.__file__).parent)],
                            env={**os.environ, setting[1]: setting[2]}, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    assert int(result.stdout) < 120, f"{result.stdout.strip()} MB still held after eight uploads"
