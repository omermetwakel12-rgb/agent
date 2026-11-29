"""A real local Piper adapter.

Piper is small, CPU-only and genuinely multilingual (Arabic, en-GB, en-US
voices exist). It has no emotional controls: only speaking rate is exposed via
``length_scale``. The adapter therefore applies rate and reports the rest as
limitations rather than pretending emotion was rendered.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import wave
from pathlib import Path

from ..instruction import VoiceInstruction
from .base import AudioResult, Capabilities, CostClass, EmotionControl, EngineInfo, TTSEngine

# Piper voice checkpoints that exist upstream (rhasspy/piper-voices).
VOICE_FOR = {
    "ar": "ar_JO-kareem-medium",
    "en-GB": "en_GB-alan-medium",
    "en-US": "en_US-lessac-medium",
}

DEFAULT_DATA_DIRS = (
    Path(os.environ.get("JARVIS_PIPER_DATA", "")) if os.environ.get("JARVIS_PIPER_DATA") else None,
    Path.home() / ".local/share/piper-voices",
    Path("/usr/share/piper-voices"),
)


def data_dir() -> Path:
    for d in DEFAULT_DATA_DIRS:
        if d and d.exists():
            return d
    return Path.home() / ".local/share/piper-voices"


def model_path(language: str) -> Path | None:
    name = VOICE_FOR.get(language)
    if not name:
        return None
    candidate = data_dir() / f"{name}.onnx"
    return candidate if candidate.exists() else None


class PiperEngine(TTSEngine):
    info = EngineInfo(
        name="piper",
        repo="https://github.com/rhasspy/piper",
        summary="Fast CPU neural TTS. Small models, many languages. No emotion controls.",
        capabilities=Capabilities(
            languages=frozenset({"ar", "en"}),
            dialects=frozenset({"ar-MSA", "en-GB", "en-US"}),
            emotion_control=EmotionControl.NONE,
            supports_laughter=False,
            supports_nonverbal=False,
            supports_speed=True,
            supports_pitch=False,
            supports_streaming=False,
            sample_rate=22050,
            license="MIT (engine), voice models CC BY / MIT depending on voice",
            commercial_use=True,
            hardware="cpu",
            cost=CostClass.FREE_LOCAL,
            verified=True,
            verified_note="synthesised ar/en-GB/en-US in this repository; see docs/jarvis/benchmark.md",
        ),
        install_hint="pip install piper-tts && python -m piper.download_voices <voice> --data-dir ~/.local/share/piper-voices",
    )

    def _binary(self) -> list[str] | None:
        exe = shutil.which("piper")
        if exe:
            return [exe]
        try:
            import piper  # noqa: F401

            return ["python3", "-m", "piper"]
        except Exception:
            return None

    def available(self) -> tuple[bool, str]:
        binary = self._binary()
        if not binary:
            return False, "piper not installed (pip install piper-tts)"
        have = [k for k in VOICE_FOR if model_path(k)]
        if not have:
            return False, f"no voice models under {data_dir()}"
        return True, "voices: " + ", ".join(have)

    def synthesize(self, instruction: VoiceInstruction, out_path: Path) -> AudioResult:
        binary = self._binary()
        key = instruction.accent if instruction.accent in VOICE_FOR else instruction.language
        model = model_path(key)
        if not binary or not model:
            return AudioResult(None, "piper", 22050, 0.0, 0.0, ok=False, error="piper or voice model missing")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        length_scale = 1.0 / max(0.5, min(1.6, instruction.speed))
        silence = min(0.8, sum(p.ms for p in instruction.pauses) / 1000.0 / max(1, len(instruction.pauses) or 1))
        cmd = [
            *binary,
            "--model", str(model),
            "--output_file", str(out_path),
            "--length_scale", f"{length_scale:.3f}",
            "--sentence_silence", f"{silence:.2f}",
        ]
        started = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd,
                input=instruction.text,
                capture_output=True,
                text=True,
                timeout=180,
            )
        except subprocess.TimeoutExpired:
            return AudioResult(None, "piper", 22050, 0.0, time.perf_counter() - started, ok=False, error="timeout")
        latency = time.perf_counter() - started
        if proc.returncode != 0 or not out_path.exists():
            return AudioResult(None, "piper", 22050, 0.0, latency, ok=False, error=(proc.stderr or "piper failed")[-300:])
        duration, rate = _wav_stats(out_path)
        limitations = []
        if instruction.emotion.behaviors:
            limitations.append("piper cannot render nonverbal vocal events; they were dropped")
        if abs(instruction.pitch_semitones) > 0.01:
            limitations.append("piper has no pitch control; pitch guidance ignored")
        limitations.append("piper has no emotional conditioning; delivery is neutral")
        return AudioResult(
            path=out_path,
            engine="piper",
            sample_rate=rate,
            duration_s=duration,
            latency_s=latency,
            applied=[f"length_scale={length_scale:.3f}", f"sentence_silence={silence:.2f}"],
            limitations=limitations,
        )


def _wav_stats(path: Path) -> tuple[float, int]:
    with wave.open(str(path), "rb") as w:
        frames = w.getnframes()
        rate = w.getframerate()
        return (frames / float(rate) if rate else 0.0), rate
