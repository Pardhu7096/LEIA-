"""Provider-independent voiceover. Every provider writes one 48 kHz mono WAV per line.

Providers
- ``silent``   : timed silence for pipeline tests (no cost, no network).
- ``recorded`` : a human recording per line, ``<line_id>.wav|.mp3|.m4a`` (no cost).
- ``sarvam``   : Sarvam AI Bulbul TTS (paid). Refuses to run unless the caller
                 passes ``allow_paid=True`` *and* SARVAM_API_KEY and SARVAM_SPEAKER
                 are set. The key is read from the environment and never logged.
"""

from __future__ import annotations

import base64
import os
import wave
from pathlib import Path

from . import tools
from .script import Line, speech_text

SAMPLE_RATE = 48_000
SARVAM_URL = "https://api.sarvam.ai/text-to-speech"
SARVAM_INR_PER_1000_CHARS = {"bulbul:v3": 3.00, "bulbul:v4-flash": 2.00}  # pay-as-you-go, 2026-11-28


class VoiceError(RuntimeError):
    pass


def write_silence(path: Path, seconds: float) -> None:
    frames = int(round(seconds * SAMPLE_RATE))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(b"\x00\x00" * frames)


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as source:
        return source.getnframes() / source.getframerate()


def normalise(source: Path, target: Path) -> float:
    """Any audio file -> 48 kHz mono 16-bit WAV, leading/trailing silence trimmed."""
    trim = ("silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.05,"
            "areverse,silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.08,areverse")
    tools.ffmpeg(["-i", str(source), "-af", trim, "-ac", "1", "-ar", str(SAMPLE_RATE),
                  "-c:a", "pcm_s16le", str(target)])
    seconds = wav_seconds(target)
    if seconds < 0.3:
        raise VoiceError(f"{source.name} has no audible speech")
    return seconds


class SilentVoice:
    name = "silent"
    paid = False

    @staticmethod
    def estimate(text: str) -> float:
        """Roughly natural Telugu-English pace: about 2.4 words per second."""
        return round(max(1.4, len(text.split()) / 2.4 + 0.4), 2)

    def synthesize(self, line: Line, out: Path) -> float:
        seconds = self.estimate(speech_text(line))
        write_silence(out, seconds)
        return seconds


class RecordedVoice:
    name = "recorded"
    paid = False

    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def source(self, line: Line) -> Path:
        for suffix in (".wav", ".mp3", ".m4a"):
            path = self.directory / f"{line.id}{suffix}"
            if path.is_file():
                return path
        raise VoiceError(f"No recording for line '{line.id}' in {self.directory}")

    def check(self, lines: list[Line]) -> None:
        missing = [line.id for line in lines if not any(
            (self.directory / f"{line.id}{s}").is_file() for s in (".wav", ".mp3", ".m4a"))]
        if missing:
            raise VoiceError("Missing recordings: " + ", ".join(missing))

    def synthesize(self, line: Line, out: Path) -> float:
        return normalise(self.source(line), out)


class SarvamVoice:
    name = "sarvam"
    paid = True

    def __init__(self, allow_paid: bool = False, model: str | None = None,
                 speaker: str | None = None, pace: float = 1.0, client=None):
        if not allow_paid:
            raise VoiceError("Sarvam is a paid API. Re-run with --allow-paid after approval.")
        self.key = os.getenv("SARVAM_API_KEY")
        if not self.key:
            raise VoiceError("Set SARVAM_API_KEY in the environment (never in a file in Git).")
        self.model = model or os.getenv("SARVAM_MODEL", "bulbul:v3")
        self.speaker = speaker or os.getenv("SARVAM_SPEAKER")
        if not self.speaker:
            raise VoiceError("Set SARVAM_SPEAKER to the approved female voice for the chosen model.")
        if not 0.5 <= pace <= 2.0:
            raise VoiceError("pace must be between 0.5 and 2.0")
        self.pace = pace
        self.client = client

    def payload(self, text: str) -> dict:
        return {
            "text": text,
            "language_code": "te-IN",
            "model": self.model,
            "speaker": self.speaker,
            "pace": self.pace,
            "speech_sample_rate": SAMPLE_RATE,
            "enable_preprocessing": True,
            "output_audio_codec": "wav",
        }

    def synthesize(self, line: Line, out: Path) -> float:
        import httpx

        client = self.client or httpx.Client(timeout=60)
        try:
            response = client.post(
                SARVAM_URL, json=self.payload(speech_text(line)),
                headers={"api-subscription-key": self.key},
            )
        except httpx.HTTPError as error:
            raise VoiceError(f"Sarvam request failed ({type(error).__name__})") from None
        if response.status_code != 200:
            raise VoiceError(f"Sarvam returned HTTP {response.status_code}")
        try:
            audio = base64.b64decode(response.json()["audios"][0])
        except (KeyError, IndexError, ValueError, TypeError):
            raise VoiceError("Sarvam response had no audio") from None
        raw = out.with_suffix(".sarvam.wav")
        raw.write_bytes(audio)
        return normalise(raw, out)


def estimate_cost(lines: list[Line], model: str = "bulbul:v3") -> tuple[int, float]:
    """(characters, rupees) a Sarvam render of these lines would cost."""
    characters = sum(len(speech_text(line)) for line in lines)
    return characters, round(characters / 1000 * SARVAM_INR_PER_1000_CHARS.get(model, 3.0), 2)


def make_provider(kind: str, *, recorded_dir: Path | None = None, allow_paid: bool = False):
    if kind == "silent":
        return SilentVoice()
    if kind == "recorded":
        if recorded_dir is None:
            raise VoiceError("--recorded-dir is required for recorded voice")
        return RecordedVoice(recorded_dir)
    if kind == "sarvam":
        return SarvamVoice(allow_paid=allow_paid)
    raise VoiceError(f"Unknown voice provider '{kind}'")
