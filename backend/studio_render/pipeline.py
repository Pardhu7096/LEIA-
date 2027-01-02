"""One reel render, shared by the CLI and the job worker."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import qc
from .compose import MAX_SECONDS, compose, plan_timeline
from .script import Script, build_script, speech_text, validate
from .voice import estimate_cost

RENDERER_VERSION = "reel-mvp-2"
DROP_ORDER = ("convince_trust", "convince_highlights")


class RenderAborted(RuntimeError):
    """The caller asked to stop (for example, the worker lost its lease)."""


@dataclass
class RenderResult:
    output: Path
    captions: Path
    script: Script
    report: dict
    manifest: dict
    voice: str
    narration_chars: int
    narration_cost_micro_inr: int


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


def render_reel(snapshot: dict, *, media_dir: Path, logo: Path, fonts_dir: Path, provider,
                run_dir: Path, test_assets: bool, blocked: str | None,
                should_abort: Callable[[], bool] = lambda: False) -> RenderResult:
    """``blocked``: why this listing may not be published, or None once verified. Every reel that
    is not publishable carries the NOT FOR PUBLICATION banner in every frame, and the report
    records whether it does."""
    banner = test_assets or blocked is not None or provider.name == "silent"

    def checkpoint():
        if should_abort():
            raise RenderAborted("Render stopped")

    script = build_script(snapshot)
    if hasattr(provider, "check"):
        provider.check(script.lines)
    work = run_dir / "work"
    (work / "voice").mkdir(parents=True, exist_ok=True)

    wavs, durations = {}, {}
    for line in script.lines:
        checkpoint()
        target = work / "voice" / f"{line.id}.wav"
        durations[line.id] = provider.synthesize(line, target)
        wavs[line.id] = target
    script = fit(script, durations, snapshot)
    checkpoint()

    output = run_dir / "reel.mp4"
    manifest = compose(script, snapshot, wavs=wavs, durations=durations, media_dir=media_dir, logo=logo,
                       fonts_dir=fonts_dir, work=work, output=output, test_banner=banner)
    checkpoint()
    script_dict = script.to_dict()
    (run_dir / "script.json").write_text(json.dumps(script_dict, indent=2, ensure_ascii=False), encoding="utf-8")
    (run_dir / "post-caption.txt").write_text(post_copy(script), encoding="utf-8")

    report = qc.run_qc(output, script=script_dict, captions=work / "captions.ass", placeholders=test_assets,
                       silent_voice=provider.name == "silent", blocked=blocked)
    report["voice"] = provider.name
    report["banner"] = manifest["test_banner"]  # what was composed, not what was asked for
    report["timeline_seconds"] = manifest["total_seconds"]
    report["renderer"] = RENDERER_VERSION
    qc.save(report, run_dir / "qc.json")

    chars = sum(len(speech_text(line)) for line in script.lines)
    cost = int(round(estimate_cost(script.lines)[1] * 1_000_000)) if provider.paid else 0
    return RenderResult(output, output.with_suffix(".srt"), script, report, manifest,
                        provider.name, chars, cost)
