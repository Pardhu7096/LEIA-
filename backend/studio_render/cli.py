"""Command line for local reel generation. Run from the backend folder:

    python -m studio_render test-assets --out <dir>
    python -m studio_render script --snapshot job.json
    python -m studio_render render --snapshot job.json --media-dir <dir> --logo logo.png \
        --fonts-dir <dir> --voice silent|recorded|sarvam [--recorded-dir <dir>] [--allow-paid] \
        --out <dir> [--internal-test]
    python -m studio_render qc <reel.mp4>

Nothing here publishes anything. Paid voice calls need --allow-paid.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from . import placeholders, qc
from .compose import MAX_SECONDS, ComposeError, compose, plan_timeline
from .script import Script, ScriptError, build_script, speech_text, validate
from .tools import ToolError
from .voice import VoiceError, estimate_cost, make_provider

DROP_ORDER = ("convince_trust", "convince_highlights")


def load_snapshot(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    # Accept the job detail from GET /staff/marketing/jobs/{id} or a bare snapshot.
    return data.get("property_snapshot", data)


def fit(script: Script, durations: dict, snapshot: dict) -> Script:
    """Drop optional convince lines (never the CTA) until the reel fits 35 s."""
    for line_id in DROP_ORDER:
        _, _, total = plan_timeline(script, durations)
        if total <= MAX_SECONDS:
            break
        if any(line.id == line_id for line in script.lines):
            script = script.without(line_id)
    validate(script, snapshot)
    return script


def post_copy(script: Script) -> str:
    """Draft caption for Metricool, made only from the script's verified lines."""
    te = "\n".join(line.te for line in script.lines)
    en = "\n".join(line.en for line in script.lines)
    return f"{te}\n\n{en}\n"


def cmd_script(args) -> int:
    snapshot = load_snapshot(args.snapshot)
    script = build_script(snapshot)
    chars, rupees = estimate_cost(script.lines)
    for line in script.lines:
        print(f"[{line.section:8}] {line.id}\n  TE: {line.te}\n  EN: {line.en}\n  SAY: {speech_text(line)}")
    print(f"\nSarvam estimate (bulbul:v3, not called): {chars} characters ≈ ₹{rupees}")
    return 0


def cmd_test_assets(args) -> int:
    result = placeholders.create(Path(args.out))
    print(json.dumps(result, indent=2))
    return 0


def cmd_render(args) -> int:
    snapshot = load_snapshot(args.snapshot)
    media_dir, logo = Path(args.media_dir), Path(args.logo)
    test_assets = placeholders.is_placeholder(media_dir, logo, Path(args.snapshot)) or \
        bool(snapshot.get("_test_fixture"))
    if test_assets and not args.internal_test:
        print("Placeholder assets detected. Re-run with --internal-test (output is never publishable).",
              file=sys.stderr)
        return 2
    if not logo.is_file():
        print(f"Logo not found: {logo}", file=sys.stderr)
        return 2

    script = build_script(snapshot)
    provider = make_provider(args.voice, recorded_dir=Path(args.recorded_dir) if args.recorded_dir else None,
                             allow_paid=args.allow_paid)
    if hasattr(provider, "check"):
        provider.check(script.lines)
    if provider.paid:
        chars, rupees = estimate_cost(script.lines)
        print(f"Paid voice: {chars} characters ≈ ₹{rupees}")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = Path(args.out) / f"{(snapshot.get('property_id') or 'property')[:8]}-v{script.property_version}-{stamp}"
    work = run_dir / "work"
    (work / "voice").mkdir(parents=True, exist_ok=True)

    wavs, durations = {}, {}
    for line in script.lines:
        target = work / "voice" / f"{line.id}.wav"
        durations[line.id] = provider.synthesize(line, target)
        wavs[line.id] = target
    script = fit(script, durations, snapshot)

    output = run_dir / "reel.mp4"
    manifest = compose(script, snapshot, wavs=wavs, durations=durations, media_dir=media_dir, logo=logo,
                       fonts_dir=Path(args.fonts_dir), work=work, output=output, test_banner=test_assets)
    script_dict = script.to_dict()
    (run_dir / "script.json").write_text(json.dumps(script_dict, indent=2, ensure_ascii=False), encoding="utf-8")
    (run_dir / "post-caption.txt").write_text(post_copy(script), encoding="utf-8")

    report = qc.run_qc(output, script=script_dict, captions=work / "captions.ass", placeholders=test_assets,
                       silent_voice=provider.name == "silent")
    report["voice"] = provider.name
    report["timeline_seconds"] = manifest["total_seconds"]
    qc.save(report, run_dir / "qc.json")
    print(qc.format_report(report))
    print(f"\nReel: {output}")
    return 0 if report["passed"] else 1


def cmd_qc(args) -> int:
    video = Path(args.video)
    run_dir = video.parent
    script_path = run_dir / "script.json"
    script = json.loads(script_path.read_text(encoding="utf-8")) if script_path.is_file() else None
    report = qc.run_qc(video, script=script, captions=run_dir / "work" / "captions.ass",
                       placeholders=args.internal_test)
    print(qc.format_report(report))
    return 0 if report["passed"] else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m studio_render", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("script", help="print the 3C script for review")
    p.add_argument("--snapshot", required=True)
    p.set_defaults(func=cmd_script)

    p = sub.add_parser("test-assets", help="create labelled placeholder assets")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_test_assets)

    p = sub.add_parser("render", help="render a reel locally")
    p.add_argument("--snapshot", required=True, help="job detail JSON or bare snapshot")
    p.add_argument("--media-dir", required=True, help="files named <media id>.<ext>")
    p.add_argument("--logo", required=True, help="official LEIA logo PNG with transparency")
    p.add_argument("--fonts-dir", default=os.getenv("LEIA_STUDIO_FONTS", ""), required=not os.getenv("LEIA_STUDIO_FONTS"))
    p.add_argument("--voice", choices=("silent", "recorded", "sarvam"), default="silent")
    p.add_argument("--recorded-dir")
    p.add_argument("--allow-paid", action="store_true", help="permit paid TTS calls")
    p.add_argument("--out", required=True)
    p.add_argument("--internal-test", action="store_true", help="allow placeholder assets")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("qc", help="re-run quality checks on a reel")
    p.add_argument("video")
    p.add_argument("--internal-test", action="store_true")
    p.set_defaults(func=cmd_qc)

    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # Telugu on Windows consoles
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        return args.func(args)
    except (ScriptError, VoiceError, ComposeError, ToolError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
