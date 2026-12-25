"""Digital Studio reel pipeline. Unit tests need nothing; the render test needs
FFmpeg (set LEIA_FFMPEG_DIR) and Noto fonts (set LEIA_STUDIO_FONTS)."""

import copy
import json
import os
import sys
import wave
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from studio_render import captions, compose, placeholders, qc, script, voice  # noqa: E402
from studio_render.script import Line, ScriptError, build_script  # noqa: E402

SNAPSHOT = placeholders.SNAPSHOT


def snap(**changes):
    data = copy.deepcopy(SNAPSHOT)
    data["property"].update(changes)
    return data


# ------------------------------------------------------------------ script


@pytest.mark.parametrize(("price", "te", "en"), [
    (6_500_000, "₹65 లక్షలు", "₹65 lakh"),
    (7_250_000, "₹72.5 లక్షలు", "₹72.5 lakh"),
    (10_000_000, "₹1 కోటి", "₹1 crore"),
    (12_500_000, "₹1.25 కోట్లు", "₹1.25 crore"),
    (6_543_210, "₹65,43,210", "₹65,43,210"),  # never rounded
    (95_000, "₹95,000", "₹95,000"),
])
def test_price_is_exact(price, te, en):
    assert script.format_price(price) == (te, en)


def test_area_and_phone_formatting():
    assert script.format_area(1180) == "1,180"
    assert script.format_area("1250.50") == "1,250.5"
    assert script.indian_group(12345678) == "1,23,45,678"
    assert script.format_phone("+919876543210") == "+91 98765 43210"
    with pytest.raises(ScriptError):
        script.format_area("12.345")


def test_script_follows_3c_and_uses_only_facts():
    result = build_script(SNAPSHOT)
    ids = [line.id for line in result.lines]
    assert ids == ["capture_hook", "capture_specs", "convince_price", "convince_highlights",
                   "convert_cta", "convert_call"]
    text = json.dumps(result.to_dict(), ensure_ascii=False)
    assert "Madhurawada" in text and "₹65" in text and "1,180" in text and "2 BHK" in text
    assert "లేయా" in result.lines[-2].te and "LEIA" in result.lines[-2].en
    assert "Book a consultation" in result.lines[-2].en
    assert all("LEIA" not in line.te for line in result.lines)


def test_unverified_project_facts_are_left_out():
    result = build_script(snap(project_source="owner_reported", parking_source="unknown"))
    assert "convince_highlights" not in [line.id for line in result.lines]


def test_highlights_capped_and_parking_needs_verified_source():
    items = script.highlights(snap(amenities=["gym", "pool", "garden"])["property"])
    assert len(items) == script.MAX_HIGHLIGHTS
    only_parking = script.highlights(snap(project_source="unknown")["property"])
    assert [key for key, _, _ in only_parking] == ["car_parking_spaces"]


def test_rera_only_when_verified():
    unverified = build_script(snap(rera_number="P02400001234", rera_verified=False, builder_name=None))
    assert "convince_trust" not in [line.id for line in unverified.lines]
    verified = build_script(snap(rera_number="P02400001234", rera_verified=True, builder_name="Test Builders"))
    trust = next(line for line in verified.lines if line.id == "convince_trust")
    assert "P02400001234" in trust.en and "Test Builders" in trust.en


def test_phone_needs_verification():
    data = copy.deepcopy(SNAPSHOT)
    data["agent"].pop("phone_verified_at")
    assert "convert_call" not in [line.id for line in build_script(data).lines]


@pytest.mark.parametrize("missing", ["price", "area_sqft", "bedrooms", "property_type"])
def test_missing_core_fact_is_refused(missing):
    with pytest.raises(ScriptError):
        build_script(snap(**{missing: None}))


def test_validator_rejects_invented_numbers_and_claims():
    result = build_script(SNAPSHOT)
    bad = copy.deepcopy(result)
    bad.lines[2].en = "Price: ₹60 lakh"
    with pytest.raises(ScriptError, match="not a verified fact"):
        script.validate(bad, SNAPSHOT)
    bad = copy.deepcopy(result)
    bad.lines[0].en = "The best flat in Madhurawada"
    with pytest.raises(ScriptError, match="banned claim"):
        script.validate(bad, SNAPSHOT)


def test_private_fields_never_used():
    data = snap(owner_name="PRIVATE", owner_phone="+911111111111", agent_notes="PRIVATE")
    assert "PRIVATE" not in json.dumps(build_script(data).to_dict())


def test_speech_text_spells_symbols():
    line = Line("x", "capture", "2 BHK ₹65 లక్షలు CCTV కాల్ చేయండి: +91 98765 43210", "x", "media")
    spoken = script.speech_text(line)
    assert "₹" not in spoken and "BHK" not in spoken and "CCTV" not in spoken
    assert "9 1 9 8 7 6 5 4 3 2 1 0" in spoken


# ------------------------------------------------------------------ voice


def test_silent_voice_writes_timed_wav(tmp_path):
    line = build_script(SNAPSHOT).lines[0]
    seconds = voice.SilentVoice().synthesize(line, tmp_path / "a.wav")
    assert seconds >= 1.4
    assert voice.wav_seconds(tmp_path / "a.wav") == pytest.approx(seconds, abs=0.01)


def test_recorded_voice_reports_missing_lines(tmp_path):
    lines = build_script(SNAPSHOT).lines
    (tmp_path / "capture_hook.wav").write_bytes(b"")
    with pytest.raises(voice.VoiceError, match="Missing recordings"):
        voice.RecordedVoice(tmp_path).check(lines)


def test_sarvam_refuses_without_explicit_paid_approval(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "test-not-real")
    monkeypatch.setenv("SARVAM_SPEAKER", "test")
    with pytest.raises(voice.VoiceError, match="paid"):
        voice.make_provider("sarvam")
    monkeypatch.delenv("SARVAM_API_KEY")
    with pytest.raises(voice.VoiceError, match="SARVAM_API_KEY"):
        voice.make_provider("sarvam", allow_paid=True)


def test_sarvam_request_shape_without_network(monkeypatch, tmp_path):
    monkeypatch.setenv("SARVAM_API_KEY", "test-not-real")
    monkeypatch.setenv("SARVAM_SPEAKER", "approved_female")
    seen = {}

    def handler(request):
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx.Response(500)

    provider = voice.SarvamVoice(allow_paid=True, client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(voice.VoiceError, match="HTTP 500"):
        provider.synthesize(build_script(SNAPSHOT).lines[0], tmp_path / "a.wav")
    assert seen["headers"]["api-subscription-key"] == "test-not-real"
    body = seen["body"]
    assert body["language_code"] == "te-IN" and body["model"] == "bulbul:v3"
    assert body["speaker"] == "approved_female" and body["enable_preprocessing"] is True
    assert "BHK" not in body["text"]


def test_cost_estimate():
    chars, rupees = voice.estimate_cost(build_script(SNAPSHOT).lines)
    assert 100 < chars < 600 and rupees == round(chars * 3 / 1000, 2)


# ------------------------------------------------------------------ captions


def test_latin_runs_use_latin_font_and_override_text_is_escaped():
    tagged = captions.tag_latin_runs("Madhurawada లో 2 BHK {\\b1}")
    assert "{\\fnNoto Sans}Madhurawada{\\fnNoto Sans Telugu}" in tagged
    assert "{\\fnNoto Sans}BHK" in tagged
    assert "{\\b1}" not in tagged


def test_ass_and_srt(tmp_path):
    lines = build_script(SNAPSHOT).lines
    cues = [captions.Cue(line, i * 3.0, i * 3.0 + 2.5) for i, line in enumerate(lines)]
    captions.write_ass(cues, tmp_path / "c.ass", total=21.0, test_banner=True)
    text = (tmp_path / "c.ass").read_text(encoding="utf-8-sig")
    assert "PlayResX: 1080" in text and "PlayResY: 1920" in text
    assert captions.TEST_BANNER in text
    assert text.count(",CTA_TE,") == 2  # both convert lines on the end card
    captions.write_srt(cues, tmp_path / "c.srt")
    assert "00:00:03,000 --> 00:00:05,500" in (tmp_path / "c.srt").read_text(encoding="utf-8")


# ------------------------------------------------------------------ timeline


def test_timeline_is_continuous_and_reaches_minimum():
    result = build_script(SNAPSHOT)
    durations = {line.id: 2.4 for line in result.lines}  # typical spoken line
    cues, groups, total = compose.plan_timeline(result, durations)
    assert total >= compose.MIN_SECONDS
    starts = [start for start, _ in groups]
    assert starts[0] == 0.0 and starts == sorted(starts)
    assert groups[-1][1] == ["convert_cta", "convert_call"]  # one end card
    assert all(b.start > a.start for a, b in zip(cues, cues[1:]))
    # Padding goes into pauses, so the end card stays short.
    assert total - groups[-1][0] < 8


def test_long_scripts_drop_optional_lines_not_the_cta():
    from studio_render.cli import fit

    result = build_script(snap(builder_name="Test Builders", rera_number="P02400001234", rera_verified=True))
    durations = {line.id: 6.0 for line in result.lines}
    fitted = fit(result, durations, snap(builder_name="Test Builders", rera_number="P02400001234",
                                         rera_verified=True))
    ids = [line.id for line in fitted.lines]
    assert "convert_cta" in ids and "convince_trust" not in ids


def test_media_only_from_snapshot(tmp_path):
    (tmp_path / f"{placeholders.IDS['cover']}.jpg").write_bytes(b"x")
    (tmp_path / "unrelated.jpg").write_bytes(b"x")
    media = compose.find_media(SNAPSHOT, tmp_path)
    assert [p.name for p in media.covers] == [f"{placeholders.IDS['cover']}.jpg"]
    assert media.photos == [] and media.walkthroughs == []
    with pytest.raises(compose.ComposeError):
        compose.find_media(SNAPSHOT, tmp_path / "empty")


def test_moov_detection(tmp_path):
    def box(kind, payload=b""):
        return (8 + len(payload)).to_bytes(4, "big") + kind + payload

    fast = tmp_path / "fast.mp4"
    fast.write_bytes(box(b"ftyp", b"isom") + box(b"moov") + box(b"mdat", b"x" * 10))
    slow = tmp_path / "slow.mp4"
    slow.write_bytes(box(b"ftyp", b"isom") + box(b"mdat", b"x" * 10) + box(b"moov"))
    assert qc.moov_before_mdat(fast) and not qc.moov_before_mdat(slow)


def test_placeholder_detection(tmp_path):
    assert not placeholders.is_placeholder(tmp_path)
    (tmp_path / placeholders.MARKER).write_text("x")
    assert placeholders.is_placeholder(tmp_path)
    assert placeholders.is_placeholder(Path("x/test-logo-NOT-OFFICIAL.png"))


# ------------------------------------------------------------------ end to end


@pytest.mark.skipif(not (os.getenv("LEIA_FFMPEG_DIR") and os.getenv("LEIA_STUDIO_FONTS")),
                    reason="needs LEIA_FFMPEG_DIR and LEIA_STUDIO_FONTS")
def test_render_placeholder_reel_end_to_end(tmp_path):
    from studio_render.cli import main

    assets = placeholders.create(tmp_path / "assets")
    common = ["render", "--snapshot", assets["snapshot"], "--media-dir", assets["media_dir"],
              "--logo", assets["logo"], "--voice", "silent", "--out", str(tmp_path / "out")]
    assert main(common) == 2  # placeholders refused without --internal-test
    assert main([*common, "--internal-test"]) == 0
    [run] = list((tmp_path / "out").iterdir())
    report = json.loads((run / "qc.json").read_text(encoding="utf-8"))
    assert report["passed"] and not report["publishable"]
    assert (run / "reel.mp4").is_file() and (run / "reel.srt").is_file()
    with wave.open(str(run / "work" / "narration.wav")) as narration:
        assert narration.getframerate() == 48000
