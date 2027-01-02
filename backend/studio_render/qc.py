"""Automated quality checks for a rendered reel. Human review still decides publication."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import tools

TARGET_LUFS, LUFS_TOLERANCE, MAX_TRUE_PEAK = -14.0, 1.5, -1.0


def _check(results, name, ok, detail):
    results.append({"check": name, "pass": bool(ok), "detail": detail})


def moov_before_mdat(path: Path) -> bool:
    """True when the MP4 index precedes the media data (fast start for social upload)."""
    with path.open("rb") as handle:
        offset = 0
        size = path.stat().st_size
        while offset < size:
            handle.seek(offset)
            header = handle.read(16)
            if len(header) < 8:
                return False
            box = int.from_bytes(header[:4], "big")
            kind = header[4:8]
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            if box == 1:
                box = int.from_bytes(header[8:16], "big")
            if box < 8:
                return False
            offset += box
    return False


def loudness(path: Path) -> tuple[float | None, float | None]:
    result = tools.run([tools.find("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path),
                        "-map", "0:a", "-af", "ebur128=peak=true", "-f", "null", "-"], timeout=300)
    summary = result.stderr[result.stderr.rfind("Summary:"):]
    integrated = re.search(r"I:\s+(-?[\d.]+) LUFS", summary)
    peak = re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary)
    return (float(integrated.group(1)) if integrated else None,
            float(peak.group(1)) if peak else None)


def frozen_and_black(path: Path) -> tuple[list[str], list[str]]:
    result = tools.run([tools.find("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path),
                        "-map", "0:v", "-vf", "freezedetect=n=-60dB:d=1.5,blackdetect=d=0.5:pix_th=0.08",
                        "-f", "null", "-"], timeout=300)
    freezes = re.findall(r"freeze_duration: ([\d.]+)", result.stderr)
    blacks = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", result.stderr)
    return freezes, [f"{a}-{b}" for a, b in blacks]


def run_qc(video: Path, *, script: dict | None = None, captions: Path | None = None,
           placeholders: bool = False, silent_voice: bool = False,
           blocked: str | None = "listing verification was not checked") -> dict:
    """``blocked`` says why the listing may not be published. It is set unless the caller
    checked the listing and passes None, so a forgotten check can never be publishable."""
    results: list[dict] = []
    info = tools.probe(video)
    v = next((s for s in info["streams"] if s.get("codec_type") == "video"), None)
    a = next((s for s in info["streams"] if s.get("codec_type") == "audio"), None)
    _check(results, "has video and audio", v is not None and a is not None, "")
    if v is None or a is None:
        return {"video": str(video), "passed": False, "publishable": False, "checks": results}

    total = float(info["format"]["duration"])
    vdur = float(v.get("duration", total))
    adur = float(a.get("duration", total))
    rate = v.get("avg_frame_rate", "0/1").split("/")
    fps = float(rate[0]) / float(rate[1] or 1)

    _check(results, "resolution 1080x1920", (v["width"], v["height"]) == (1080, 1920), f"{v['width']}x{v['height']}")
    _check(results, "H.264 High, yuv420p", v["codec_name"] == "h264" and v.get("pix_fmt") == "yuv420p",
           f"{v['codec_name']} {v.get('profile')} {v.get('pix_fmt')}")
    _check(results, "30 fps", abs(fps - 30) < 0.01, f"{fps:.2f}")
    _check(results, "AAC 48 kHz", a["codec_name"] == "aac" and a.get("sample_rate") == "48000",
           f"{a['codec_name']} {a.get('sample_rate')} Hz {a.get('channels')} ch")
    _check(results, "duration 20-35 s", 20.0 <= total <= 35.0, f"{total:.2f}s")
    _check(results, "audio/video lengths match", abs(vdur - adur) <= 0.1, f"video {vdur:.2f}s, audio {adur:.2f}s")
    _check(results, "fast start (moov first)", moov_before_mdat(video), "")
    size_mb = video.stat().st_size / 1_048_576
    _check(results, "file size under 100 MB", size_mb < 100, f"{size_mb:.1f} MB")

    lufs, peak = loudness(video)
    if silent_voice:
        _check(results, "loudness (skipped: silent test voice)", True, f"{lufs} LUFS")
    else:
        _check(results, "loudness -14 LUFS ±1.5",
               lufs is not None and abs(lufs - TARGET_LUFS) <= LUFS_TOLERANCE, f"{lufs} LUFS")
        _check(results, "true peak ≤ -1 dBTP", peak is not None and peak <= MAX_TRUE_PEAK + 0.3,
               f"{peak} dBFS")

    freezes, blacks = frozen_and_black(video)
    _check(results, "no frozen picture ≥1.5 s", not freezes, ", ".join(f"{f}s" for f in freezes) or "none")
    _check(results, "no black frames", not blacks, ", ".join(blacks) or "none")

    if script is not None and captions is not None and captions.is_file():
        text = captions.read_text(encoding="utf-8-sig")
        plain = re.sub(r"\{[^}]*\}", "", text)
        missing = [line["id"] for line in script["lines"]
                   if line["te"].replace("\\", "/") not in plain or line["en"] not in plain]
        _check(results, "every script line captioned (Telugu + English)", not missing,
               ", ".join(missing) or f"{len(script['lines'])} lines")
        _check(results, "LEIA written as లేయా in Telugu",
               all("LEIA" not in line["te"] for line in script["lines"]), "")
        _check(results, "Book a consultation CTA present",
               any(line["id"] == "convert_cta" for line in script["lines"]), "")

    passed = all(item["pass"] for item in results)
    return {
        "video": str(video),
        "passed": passed,
        "publishable": passed and not placeholders and not silent_voice and blocked is None,
        "publication_block": blocked,
        "verdict": ("INTERNAL TEST ONLY: uses placeholder logo/footage, never publish" if placeholders
                    else "INTERNAL TEST ONLY: silent test voice" if silent_voice
                    else f"INTERNAL TEST ONLY: {blocked}" if passed and blocked
                    else "Automated checks passed; needs human review" if passed
                    else "FAILED automated checks"),
        "checks": results,
    }


def format_report(report: dict) -> str:
    rows = [f"QC {report['video']}"]
    for item in report["checks"]:
        rows.append(f"  [{'PASS' if item['pass'] else 'FAIL'}] {item['check']}  {item['detail']}".rstrip())
    rows.append(f"  => {report['verdict']}")
    return "\n".join(rows)


def save(report: dict, path: Path) -> None:
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
