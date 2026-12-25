"""Locate and run FFmpeg/ffprobe without changing system configuration."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

BUNDLED_BIN = Path(__file__).resolve().parents[1] / "bin"


class ToolError(RuntimeError):
    pass


def find(name: str) -> str:
    """LEIA_FFMPEG_DIR first, then backend/bin, then PATH."""
    candidates = []
    if os.getenv("LEIA_FFMPEG_DIR"):
        candidates.append(Path(os.environ["LEIA_FFMPEG_DIR"]))
    candidates.append(BUNDLED_BIN)
    for directory in candidates:
        for suffix in ("", ".exe"):
            path = directory / f"{name}{suffix}"
            if path.is_file():
                return str(path)
    found = shutil.which(name)
    if found:
        return found
    raise ToolError(f"{name} not found. Set LEIA_FFMPEG_DIR to the folder containing it.")


def run(args: list[str], cwd: Path | None = None, timeout: int = 900) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(
            args, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise ToolError(f"{Path(args[0]).name} timed out") from None
    if result.returncode != 0:
        tail = "\n".join(result.stderr.strip().splitlines()[-12:])
        raise ToolError(f"{Path(args[0]).name} failed ({result.returncode}):\n{tail}")
    return result


def ffmpeg(args: list[str], cwd: Path | None = None, timeout: int = 900):
    return run([find("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", *args], cwd, timeout)


def probe(path: Path) -> dict:
    result = run([
        find("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path),
    ], timeout=60)
    return json.loads(result.stdout)


def duration(path: Path) -> float:
    return float(probe(path)["format"]["duration"])
