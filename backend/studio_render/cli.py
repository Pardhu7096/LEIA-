"""Command line for local reel generation. Run from the backend folder:

    python -m studio_render test-assets --out <dir>
    python -m studio_render script --snapshot job.json
    python -m studio_render render --snapshot job.json --media-dir <dir> --logo logo.png \
        --fonts-dir <dir> --voice silent|recorded|sarvam [--recorded-dir <dir>] [--allow-paid] \
        --out <dir> --internal-test
    python -m studio_render qc <reel.mp4>

Nothing here publishes anything. Paid voice calls need --allow-paid.

Reels from this command are always internal tests: it reads a file and cannot check that
the listing was verified. Only studio_worker.py can produce a publishable reel.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from . import placeholders, qc
from .compose import ComposeError
from .pipeline import fit, post_copy, render_reel  # noqa: F401 (fit/post_copy re-exported)
from .script import ScriptError, build_script, speech_text
from .tools import ToolError
from .voice import VoiceError, estimate_cost, make_provider


def load_snapshot(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    # Accept the job detail from GET /staff/marketing/jobs/{id} or a bare snapshot.
    return data.get("property_snapshot", data)


def check_output_dir(out: Path) -> None:
    """Refuse to write renders inside the repository except under /studio-renders/."""
    repo = Path(__file__).resolve().parents[2]
    target = Path(out).resolve()
    if (repo == target or repo in target.parents) and (repo / "studio-renders") not in [target, *target.parents]:
        raise ComposeError(f"Write renders outside the repository or under {repo / 'studio-renders'}")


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
    if not args.internal_test:
        print("This command only makes internal test reels. Re-run with --internal-test, or use "
              "studio_worker.py for a reel that can be published.", file=sys.stderr)
        return 2
    if not logo.is_file():
        print(f"Logo not found: {logo}", file=sys.stderr)
        return 2

    check_output_dir(Path(args.out))
    script = build_script(snapshot)
    provider = make_provider(args.voice, recorded_dir=Path(args.recorded_dir) if args.recorded_dir else None,
                             allow_paid=args.allow_paid)
    if provider.paid:
        chars, rupees = estimate_cost(script.lines)
        print(f"Paid voice: {chars} characters ≈ ₹{rupees}")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = Path(args.out) / f"{(snapshot.get('property_id') or 'property')[:8]}-v{script.property_version}-{stamp}"
    result = render_reel(snapshot, media_dir=media_dir, logo=logo, fonts_dir=Path(args.fonts_dir),
                         provider=provider, run_dir=run_dir, test_assets=test_assets,
                         blocked="rendered from the command line, listing not verified")
    print(qc.format_report(result.report))
    print(f"\nReel: {result.output}")
    return 0 if result.report["passed"] else 1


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
    p.add_argument("--internal-test", action="store_true", help="required: the reel is never publishable")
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
