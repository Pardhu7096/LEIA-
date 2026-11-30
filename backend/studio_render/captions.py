"""Timed Telugu + English captions as ASS (burned in) and SRT (for upload tools).

Caption text is the script text itself, so captions always match the narration.
Telugu is set in Noto Sans Telugu; Latin runs inside Telugu lines (2 BHK,
Madhurawada, ₹65) are switched to Noto Sans so they match the English line.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .script import Line

TELUGU_FONT = "Noto Sans Telugu"
LATIN_FONT = "Noto Sans"
TEST_BANNER = "TEST PLACEHOLDER · NOT FOR PUBLICATION"


@dataclass
class Cue:
    line: Line
    start: float
    end: float


def ass_time(seconds: float) -> str:
    centis = int(round(max(0.0, seconds) * 100))
    hours, rest = divmod(centis, 360_000)
    minutes, rest = divmod(rest, 6_000)
    secs, cs = divmod(rest, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def srt_time(seconds: float) -> str:
    millis = int(round(max(0.0, seconds) * 1000))
    hours, rest = divmod(millis, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, ms = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def escape(text: str) -> str:
    """Neutralise ASS override syntax in fact text."""
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


TELUGU = re.compile(r"[ఀ-౿‌‍]")


def tag_latin_runs(text: str) -> str:
    """Wrap non-Telugu words containing letters/digits/₹ in the Latin font."""
    out = []
    for token in re.split(r"(\s+)", escape(text)):
        if token and not token.isspace() and not TELUGU.search(token) and re.search(r"[A-Za-z0-9₹]", token):
            out.append(f"{{\\fn{LATIN_FONT}}}{token}{{\\fn{TELUGU_FONT}}}")
        else:
            out.append(token)
    return "".join(out)


HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: TE,{te},68,&H00FFFFFF,&H00FFFFFF,&H64000000,&H64000000,1,0,0,0,100,100,0,0,3,16,0,2,70,70,560,1
Style: EN,{en},46,&H00C8F5DC,&H00FFFFFF,&H64000000,&H64000000,1,0,0,0,100,100,0,0,3,12,0,2,70,70,400,1
Style: CTA_TE,{te},74,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,3,2,5,70,70,0,1
Style: CTA_EN,{en},50,&H00C8F5DC,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,2,2,5,70,70,0,1
Style: TEST,{en},40,&H00FFFFFF,&H00FFFFFF,&H000000C8,&H000000C8,1,0,0,0,100,100,0,0,3,14,0,8,40,40,250,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def write_ass(cues: list[Cue], path: Path, *, total: float, test_banner: bool) -> None:
    rows = []
    endcard = [cue for cue in cues if cue.line.visual == "endcard"]
    for cue in cues:
        start, end = ass_time(cue.start), ass_time(cue.end)
        te = tag_latin_runs(cue.line.te)
        en = escape(cue.line.en)
        if cue.line.visual == "endcard":
            # Stack the convert lines in the lower-middle of the end card.
            index = endcard.index(cue)
            y = 1130 + index * 310
            end = ass_time(total)  # keep the call to action on screen to the end
            rows.append(f"Dialogue: 1,{start},{end},CTA_TE,,0,0,0,,{{\\pos(540,{y})}}{{\\fad(250,0)}}{te}")
            rows.append(f"Dialogue: 1,{start},{end},CTA_EN,,0,0,0,,{{\\pos(540,{y + 150})}}{{\\fad(250,0)}}{en}")
        else:
            rows.append(f"Dialogue: 1,{start},{end},TE,,0,0,0,,{{\\fad(120,120)}}{te}")
            rows.append(f"Dialogue: 1,{start},{end},EN,,0,0,0,,{{\\fad(120,120)}}{en}")
    if test_banner:
        rows.append(f"Dialogue: 2,{ass_time(0)},{ass_time(total)},TEST,,0,0,0,,{TEST_BANNER}")
    text = HEADER.replace("{te}", TELUGU_FONT).replace("{en}", LATIN_FONT) + "\n".join(rows) + "\n"
    path.write_text(text, encoding="utf-8-sig")


def write_srt(cues: list[Cue], path: Path) -> None:
    blocks = []
    for number, cue in enumerate(cues, 1):
        blocks.append(f"{number}\n{srt_time(cue.start)} --> {srt_time(cue.end)}\n{cue.line.te}\n{cue.line.en}\n")
    path.write_text("\n".join(blocks), encoding="utf-8")
