"""FFmpeg composition of a 1080x1920 reel from verified listing media.

Timeline
- Each script line gets its own visual segment, except the convert lines, which
  share one end card. Segment boundaries sit just before each spoken line, so
  picture changes lead the voice.
- Segments are rendered to exact-length intermediate clips (photos pan, the
  walkthrough plays in real time), then joined with crossfades. Every clip is
  rendered ``XFADE`` seconds longer than its slot so the fades never shift the
  timeline against the audio, and footage never freezes under the voice.
- Captions (ASS), the LEIA logo (top-left, hidden on the end card where it is
  shown large) and a translucent watermark are burned in last.
"""

from __future__ import annotations

import array
import json
import shutil
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import tools
from .captions import Cue, write_ass, write_srt
from .script import Script
from .voice import SAMPLE_RATE

WIDTH, HEIGHT, FPS = 1080, 1920, 30
LEAD = 0.45  # silence before the first line
GAP = 0.35  # pause between lines
MAX_GAP = 1.1  # longest pause used to reach the 20 s minimum
TAIL = 1.8  # end card hold after the last line
XFADE = 0.35
MIN_SECONDS, MAX_SECONDS = 20.0, 35.0
VIDEO_SKIP = 0.4  # skip the first moments of handheld footage
MEDIA_KINDS = {"cover", "photo", "walkthrough"}
EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov")


class ComposeError(RuntimeError):
    pass


@dataclass
class Segment:
    kind: str  # image | video | endcard
    source: str
    at: float
    length: float
    lines: list[str] = field(default_factory=list)
    source_start: float = 0.0


@dataclass
class Media:
    covers: list[Path]
    photos: list[Path]
    walkthroughs: list[Path]


def find_media(snapshot: dict, media_dir: Path) -> Media:
    """Only files whose name is a media id listed in this job's snapshot are used."""
    media = Media([], [], [])
    for item in snapshot.get("media") or []:
        kind = item.get("kind")
        if kind not in MEDIA_KINDS:
            continue
        matches = [media_dir / f"{item['id']}{ext}" for ext in EXTENSIONS]
        path = next((p for p in matches if p.is_file()), None)
        if path is None:
            continue
        {"cover": media.covers, "photo": media.photos, "walkthrough": media.walkthroughs}[kind].append(path)
    if not (media.covers or media.photos or media.walkthroughs):
        raise ComposeError(f"No listing media from the snapshot was found in {media_dir}")
    return media


def plan_timeline(script: Script, durations: dict[str, float]) -> tuple[list[Cue], list[tuple[float, list[str]]], float]:
    """Cues, (segment start, line ids) groups, and total length.

    Short scripts are stretched to the 20 s minimum by lengthening the pauses
    between lines (up to MAX_GAP), not by holding the end card.
    """
    speech = sum(durations[line.id] for line in script.lines)
    pauses = max(1, len(script.lines) - 1)
    natural = LEAD + speech + GAP * pauses + TAIL
    target = MIN_SECONDS + 0.5
    gap = GAP if natural >= target else min(MAX_GAP, GAP + (target - natural) / pauses)

    cues, groups, t = [], [], LEAD
    for line in script.lines:
        start = t
        end = start + durations[line.id]
        cues.append(Cue(line, round(start, 3), round(end + 0.2, 3)))
        boundary = 0.0 if not groups else max(0.0, start - 0.15)
        if line.visual == "endcard" and groups and groups[-1][2] == "endcard":
            groups[-1][1].append(line.id)
        else:
            groups.append((boundary, [line.id], line.visual))
        t = end + gap
    total = cues[-1].end - 0.2 + TAIL
    total = round(max(total, target), 3)
    return cues, [(start, ids) for start, ids, _ in groups], total


def assign_visuals(script: Script, groups, total: float, media: Media) -> list[Segment]:
    visual = {line.id: line.visual for line in script.lines}
    videos = [(path, tools.duration(path)) for path in media.walkthroughs]
    photos = media.photos or media.covers
    cursor = {str(path): VIDEO_SKIP for path, _ in videos}
    segments: list[Segment] = []
    photo_index, use_video_next = 0, True

    def take_video(length):
        for path, seconds in videos:
            begin = cursor[str(path)]
            if begin + length <= seconds - 0.1:
                cursor[str(path)] = begin + length
                return path, begin
        return None, 0.0

    for index, (start, ids) in enumerate(groups):
        end = groups[index + 1][0] if index + 1 < len(groups) else total
        slot = round(end - start, 3)
        length = slot + (XFADE if index + 1 < len(groups) else 0.0)
        kind_wanted = visual[ids[0]]
        if kind_wanted == "endcard":
            background = (media.covers or media.photos)
            if background:
                segments.append(Segment("endcard", str(background[0]), start, length, ids))
            else:
                path, begin = take_video(length)
                if path is None:
                    raise ComposeError("Not enough footage for the end card background")
                segments.append(Segment("endcard", str(path), start, length, ids, begin))
            continue
        if kind_wanted == "cover" and media.covers:
            segments.append(Segment("image", str(media.covers[0]), start, length, ids))
            continue
        path, begin = (take_video(length) if use_video_next or not photos else (None, 0.0))
        if path is not None:
            segments.append(Segment("video", str(path), start, length, ids, begin))
            use_video_next = False
            continue
        if not photos:
            path, begin = take_video(length)
            if path is None:
                raise ComposeError("Not enough walkthrough footage and no photos to fill the reel")
            segments.append(Segment("video", str(path), start, length, ids, begin))
            continue
        segments.append(Segment("image", str(photos[photo_index % len(photos)]), start, length, ids))
        photo_index += 1
        use_video_next = bool(videos)
    return segments


def _is_landscape(path: Path) -> bool:
    info = tools.probe(path)
    stream = next(s for s in info["streams"] if s.get("codec_type") == "video")
    width, height = int(stream["width"]), int(stream["height"])
    rotation = 0
    for data in stream.get("side_data_list", []) or []:
        rotation = int(float(data.get("rotation", 0) or 0))
    rotation = rotation or int(stream.get("tags", {}).get("rotate", 0) or 0)
    if abs(rotation) % 180 == 90:
        width, height = height, width
    return width / height > 0.75


def pan_filter(index: int, length: float, scale: float = 1.12) -> str:
    big_w, big_h = int(WIDTH * scale) // 2 * 2, int(HEIGHT * scale) // 2 * 2
    forward = f"t/{length:.3f}"
    backward = f"(1-t/{length:.3f})"
    x = forward if index % 2 == 0 else backward
    y = backward if index % 4 in (0, 3) else forward
    return (f"scale={big_w}:{big_h}:force_original_aspect_ratio=increase,crop={big_w}:{big_h},"
            f"crop={WIDTH}:{HEIGHT}:x='(iw-ow)*{x}':y='(ih-oh)*{y}'")


ENCODE = ["-an", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
          "-pix_fmt", "yuv420p"]


def render_segment(segment: Segment, index: int, out: Path, logo: Path) -> None:
    length = f"{segment.length:.3f}"
    # JPEG photos are full range; convert to the broadcast (TV) range social apps expect.
    tail = f",setsar=1,fps={FPS},scale=out_range=tv,format=yuv420p"
    if segment.kind == "image":
        tools.ffmpeg(["-loop", "1", "-framerate", str(FPS), "-t", length, "-i", segment.source,
                      "-vf", pan_filter(index, segment.length) + tail, "-t", length, *ENCODE, str(out)])
    elif segment.kind == "video":
        if _is_landscape(Path(segment.source)):
            graph = (f"split[a][b];[a]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
                     f"crop={WIDTH}:{HEIGHT},boxblur=30:2,eq=brightness=-0.1[bg];"
                     f"[b]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease[fg];"
                     f"[bg][fg]overlay=(W-w)/2:(H-h)/2{tail}")
        else:
            graph = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
                     f"crop={WIDTH}:{HEIGHT}{tail}")
        tools.ffmpeg(["-ss", f"{segment.source_start:.3f}", "-t", length, "-i", segment.source,
                      "-filter_complex", graph, "-t", length, *ENCODE, str(out)])
    else:  # end card: moving, softened listing footage with the large logo
        is_video = Path(segment.source).suffix.lower() in (".mp4", ".mov")
        source = (["-ss", f"{segment.source_start:.3f}", "-t", length, "-i", segment.source] if is_video
                  else ["-loop", "1", "-framerate", str(FPS), "-t", length, "-i", segment.source])
        background = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT}"
                      if is_video else pan_filter(index, segment.length, scale=1.3))
        graph = (f"[0:v]{background},boxblur=10:1,eq=brightness=-0.22:saturation=0.85,"
                 f"drawbox=x=0:y=0:w=iw:h=ih:color=0x064E3B@0.35:t=fill[bg];"
                 f"[1:v]format=rgba,scale=560:-1,fade=t=in:st=0:d=0.6:alpha=1[lg];"
                 f"[bg][lg]overlay=(W-w)/2:360{tail}")
        tools.ffmpeg([*source, "-loop", "1", "-framerate", str(FPS), "-t", length, "-i", str(logo),
                      "-filter_complex", graph, "-t", length, *ENCODE, str(out)])
    produced = tools.duration(out)
    if produced < segment.length - 0.05:
        raise ComposeError(f"Segment {index} is {produced:.2f}s, expected {segment.length:.2f}s")


def mix_narration(cues: list[Cue], wavs: dict[str, Path], total: float, out: Path) -> None:
    samples = array.array("h", bytes(2 * int(round(total * SAMPLE_RATE))))
    for cue in cues:
        with wave.open(str(wavs[cue.line.id]), "rb") as source:
            if source.getframerate() != SAMPLE_RATE or source.getnchannels() != 1:
                raise ComposeError(f"{cue.line.id}: voice must be 48 kHz mono")
            data = array.array("h", source.readframes(source.getnframes()))
        offset = int(round(cue.start * SAMPLE_RATE))
        end = min(len(samples), offset + len(data))
        samples[offset:end] = data[: end - offset]
    with wave.open(str(out), "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(SAMPLE_RATE)
        target.writeframes(samples.tobytes())


TARGET_LUFS = -14.0
LIMIT = 0.79  # about -2 dBFS sample peak, leaving headroom for AAC true peaks


def measure_lufs(path: Path) -> float:
    result = tools.run([tools.find("ffmpeg"), "-hide_banner", "-nostats", "-i", str(path), "-af",
                        "loudnorm=I=-14:TP=-1.5:print_format=json", "-f", "null", "-"], timeout=300)
    text = result.stderr
    return float(json.loads(text[text.rfind("{"): text.rfind("}") + 1])["input_i"])


def normalise_loudness(source: Path, target: Path) -> float:
    """Measured gain + peak limiter to -14 LUFS (social video target). Returns final LUFS.

    loudnorm's linear mode refuses gain when speech peaks are already high, and
    its dynamic mode undershoots on narration with pauses, so gain is applied
    directly and re-measured (up to three passes).
    """
    stereo = "pan=stereo|c0=c0|c1=c0"  # measure in the delivered channel layout
    stereo_source = target.with_name(target.stem + "-stereo.wav")
    tools.ffmpeg(["-i", str(source), "-af", stereo, "-c:a", "pcm_s16le", str(stereo_source)])
    current = measure_lufs(stereo_source)
    if current < -70:  # silent test voice: nothing to normalise
        shutil.copy2(stereo_source, target)
        return current
    gain = TARGET_LUFS - current
    for _ in range(3):
        tools.ffmpeg(["-i", str(stereo_source), "-af",
                      f"volume={gain:.2f}dB,alimiter=limit={LIMIT}:attack=2:release=60:level=false",
                      "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(target)])
        current = measure_lufs(target)
        if abs(current - TARGET_LUFS) <= 0.4:
            break
        gain += TARGET_LUFS - current
    return current


def compose(script: Script, snapshot: dict, *, wavs: dict[str, Path], durations: dict[str, float],
            media_dir: Path, logo: Path, fonts_dir: Path, work: Path, output: Path,
            test_banner: bool) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    media = find_media(snapshot, media_dir)
    cues, groups, total = plan_timeline(script, durations)
    if total > MAX_SECONDS:
        raise ComposeError(f"Reel would be {total:.1f}s; the limit is {MAX_SECONDS:.0f}s")
    segments = assign_visuals(script, groups, total, media)

    clips = []
    for index, segment in enumerate(segments):
        clip = work / f"segment_{index:02d}.mp4"
        render_segment(segment, index, clip, logo)
        clips.append(clip)

    write_ass(cues, work / "captions.ass", total=total, test_banner=test_banner)
    write_srt(cues, output.with_suffix(".srt"))
    mix_narration(cues, wavs, total, work / "narration-raw.wav")
    normalise_loudness(work / "narration-raw.wav", work / "narration.wav")
    fonts = work / "fonts"
    fonts.mkdir(exist_ok=True)
    for font in Path(fonts_dir).glob("*.ttf"):
        shutil.copy2(font, fonts / font.name)
    shutil.copy2(logo, work / "logo.png")

    endcard_at = next((s.at for s in segments if s.kind == "endcard"), total)
    n = len(clips)
    parts = []
    if n == 1:
        parts.append("[0:v]null[vx]")
    else:
        previous = "0:v"
        for k in range(1, n):
            offset = segments[k].at
            label = "vx" if k == n - 1 else f"x{k}"
            parts.append(f"[{previous}][{k}:v]xfade=transition=fade:duration={XFADE}:"
                         f"offset={offset:.3f}[{label}]")
            previous = label
    parts += [
        "[vx]subtitles=captions.ass:fontsdir=fonts[vs]",
        f"[{n + 1}:v]format=rgba,split=2[l1][l2]",
        "[l1]scale=210:-1[lt]",
        "[l2]scale=150:-1,colorchannelmixer=aa=0.45[wm]",
        f"[vs][lt]overlay=56:84:shortest=1:enable='lt(t,{endcard_at:.3f})'[v1]",
        "[v1][wm]overlay=48:H-h-330:shortest=1,scale=out_range=tv,format=yuv420p[vout]",
        f"[{n}:a]apad,atrim=0:{total:.3f},aresample=48000[aout]",
    ]
    inputs = []
    for clip in clips:
        inputs += ["-i", clip.name]
    inputs += ["-i", "narration.wav", "-loop", "1", "-i", "logo.png"]
    tools.ffmpeg([
        *inputs, "-filter_complex", ";".join(parts), "-map", "[vout]", "-map", "[aout]",
        "-t", f"{total:.3f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p", "-g", str(FPS * 2),
        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
        str(output.resolve()),
    ], cwd=work, timeout=1800)

    manifest = {
        "output": str(output),
        "total_seconds": total,
        "segments": [asdict(s) for s in segments],
        "cues": [{"line": c.line.id, "start": c.start, "end": c.end} for c in cues],
        "endcard_at": endcard_at,
        "test_banner": test_banner,
    }
    (work / "timeline.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
