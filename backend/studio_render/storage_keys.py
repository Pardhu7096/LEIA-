"""Private object keys for render outputs: one key per attempt, never reused."""

from __future__ import annotations

import re
from uuid import UUID

RENDER_KEY = re.compile(
    r"^renders/(?P<job>[0-9a-f-]{36})/(?P<attempt>[0-9a-f-]{36})\.(?P<ext>mp4|srt)$")


def render_key(job_id, attempt_id, ext: str) -> str:
    if ext not in ("mp4", "srt"):
        raise ValueError("Unsupported render file")
    return f"renders/{UUID(str(job_id))}/{UUID(str(attempt_id))}.{ext}"


def parse_render_key(key: str) -> tuple[UUID, UUID, str] | None:
    match = RENDER_KEY.fullmatch(key)
    if not match:
        return None
    try:
        return UUID(match["job"]), UUID(match["attempt"]), match["ext"]
    except ValueError:
        return None
