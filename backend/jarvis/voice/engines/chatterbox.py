"""Real Chatterbox adapter.

Chatterbox runs in a separate interpreter because it needs torch, which the
backend does not depend on. A long-lived worker process keeps the checkpoint in
memory: loading it costs tens of seconds and every call on CPU costs minutes, so
a process per sentence would be pointless.

The model exposes one genuine style control, ``exaggeration``. Everything else
in the instruction (speed, pitch, nonverbal events) is reported as a limitation
rather than silently ignored.
"""

from __future__ import annotations

import json
import os
import selectors
import subprocess
import sys
import time
from pathlib import Path

from ...emotions.taxonomy import Emotion
from ..instruction import VoiceInstruction
from .base import AudioResult, Capabilities, CostClass, EmotionControl, EngineInfo, TTSEngine

# Base exaggeration per emotion, before intensity scaling.
_EXAGGERATION = {
    Emotion.EXCITED: 0.85,
    Emotion.PLAYFUL: 0.80,
    Emotion.SURPRISED: 0.78,
    Emotion.URGENT: 0.70,
    Emotion.FRIENDLY: 0.58,
    Emotion.CONFIDENT: 0.55,
    Emotion.CURIOUS: 0.55,
    Emotion.SATISFIED: 0.52,
    Emotion.WARM: 0.50,
    Emotion.CONCERNED: 0.50,
    Emotion.REASSURING: 0.45,
    Emotion.EMPATHETIC: 0.45,
    Emotion.SERIOUS: 0.42,
    Emotion.NEUTRAL: 0.38,
    Emotion.THOUGHTFUL: 0.36,
    Emotion.CALM: 0.32,
}

# Styles where a lower cfg weight sounds less recited.
_CFG = {"whispered": 0.30, "cinematic": 0.40, "storytelling": 0.42, "calm_reassuring": 0.45}

# Measured here: at 0.9 the tail of a short excited sentence degenerated into
# nonsense (see docs/jarvis/benchmark.md). Keep well below that.
_MAX_EXAGGERATION = 0.75

_PROBE: dict[str, tuple[bool, str]] = {}


class ChatterboxEngine(TTSEngine):
    info = EngineInfo(
        name="chatterbox",
        repo="https://github.com/resemble-ai/chatterbox",
        summary=(
            "Resemble AI multilingual TTS (23 languages including Arabic) with a real "
            "exaggeration control and reference-audio cloning. Slow on CPU."
        ),
        capabilities=Capabilities(
            languages=frozenset({"ar", "en", "fr", "de", "es", "it", "pt", "hi", "ja", "ko", "zh"}),
            dialects=frozenset({"ar-MSA", "en"}),
            emotion_control=EmotionControl.EXAGGERATION,
            supports_laughter=False,
            supports_nonverbal=False,
            supports_speed=False,
            supports_pitch=False,
            supports_streaming=False,
            supports_voice_cloning=True,
            sample_rate=24000,
            license="MIT",
            commercial_use=True,
            hardware="cpu (slow) or gpu",
            cost=CostClass.FREE_LOCAL,
            verified=True,
            verified_note="produced ar and en audio in this repository on CPU; see docs/jarvis/benchmark.md",
        ),
        install_hint=(
            "python -m venv .toolchain/tts-venv && .toolchain/tts-venv/bin/pip install torch --index-url "
            "https://download.pytorch.org/whl/cpu && .toolchain/tts-venv/bin/pip install chatterbox-tts --no-deps "
            "+ its deps; then set JARVIS_CHATTERBOX_PYTHON=.toolchain/tts-venv/bin/python"
        ),
    )

    def __init__(self, python: str | None = None, script: Path | None = None) -> None:
        self._python = python
        self._script = script
        self._proc: subprocess.Popen | None = None
        self._log = None
        self._seq = 0

    # -- discovery ---------------------------------------------------------

    def python(self) -> str | None:
        raw = self._python or os.environ.get("JARVIS_CHATTERBOX_PYTHON", "")
        if raw and Path(raw).exists():
            return raw
        return None

    def script(self) -> Path:
        if self._script and self._script.exists():
            return self._script
        env = os.environ.get("JARVIS_CHATTERBOX_SCRIPT")
        if env and Path(env).exists():
            return Path(env)
        return Path(__file__).resolve().parents[3] / "scripts" / "chatterbox_synth.py"

    def available(self) -> tuple[bool, str]:
        python = self.python()
        if not python:
            return False, "set JARVIS_CHATTERBOX_PYTHON to an interpreter with chatterbox-tts installed"
        if not self.script().exists():
            return False, f"synthesis worker missing at {self.script()}"
        if python in _PROBE:
            return _PROBE[python]
        try:
            proc = subprocess.run(
                [python, "-c", "import chatterbox, torch; print(torch.__version__)"],
                capture_output=True,
                text=True,
                timeout=180,
            )
        except subprocess.TimeoutExpired:
            _PROBE[python] = (False, "import check timed out")
            return _PROBE[python]
        if proc.returncode != 0:
            _PROBE[python] = (False, (proc.stderr or "import failed")[-200:].strip())
            return _PROBE[python]
        _PROBE[python] = (True, f"torch {proc.stdout.strip()} via {python}")
        return _PROBE[python]

    # -- worker ------------------------------------------------------------

    def _start(self) -> subprocess.Popen:
        python = self.python()
        if not python:
            raise RuntimeError("chatterbox interpreter not configured")
        log_path = Path(os.environ.get("JARVIS_CHATTERBOX_LOG", "/tmp/jarvis-chatterbox.log"))
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = open(log_path, "ab")
        proc = subprocess.Popen(
            [python, str(self.script()), "--server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._log,
            bufsize=0,
        )
        self._proc = proc
        self._buf = b""
        return proc

    def _read_line(self, proc: subprocess.Popen, timeout_s: float) -> bytes | None:
        deadline = time.monotonic() + timeout_s
        sel = selectors.DefaultSelector()
        sel.register(proc.stdout, selectors.EVENT_READ)
        try:
            while b"\n" not in self._buf:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                if not sel.select(remaining):
                    return None
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    return None
                self._buf += chunk
            line, _, self._buf = self._buf.partition(b"\n")
            return line
        finally:
            sel.close()

    def _request(self, payload: dict, timeout_s: float) -> dict:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            proc = self._start()
        assert proc.stdin is not None
        self._seq += 1
        payload = {**payload, "id": self._seq}
        proc.stdin.write((json.dumps(payload) + "\n").encode())
        proc.stdin.flush()
        # A freshly started worker loads the checkpoint before it answers, so the
        # first call legitimately takes longer than later ones. Stray lines from
        # the model's own printing are skipped until our id comes back.
        deadline = time.monotonic() + timeout_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"chatterbox exceeded {timeout_s:.0f}s")
            line = self._read_line(proc, remaining)
            if line is None:
                raise TimeoutError(f"chatterbox exceeded {timeout_s:.0f}s")
            try:
                reply = json.loads(line)
            except ValueError:
                continue
            if isinstance(reply, dict) and reply.get("id") in (None, self._seq):
                return reply

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self._log:
            self._log.close()
            self._log = None

    # -- synthesis ---------------------------------------------------------

    def _style(self, instruction: VoiceInstruction) -> tuple[float, float, float]:
        emotion = instruction.emotion.emotion
        intensity = max(0.0, min(1.0, instruction.emotion.intensity))
        base = _EXAGGERATION.get(emotion, 0.45)
        exaggeration = max(0.0, min(_MAX_EXAGGERATION, base * (0.75 + 0.5 * intensity)))
        cfg = _CFG.get(instruction.emotion.style.value, 0.5)
        temperature = 0.55 + 0.15 * intensity
        return exaggeration, cfg, temperature

    def synthesize(self, instruction: VoiceInstruction, out_path: Path) -> AudioResult:
        ok, why = self.available()
        if not ok:
            return AudioResult(None, "chatterbox", 24000, 0.0, 0.0, ok=False, error=why)
        exaggeration, cfg, temperature = self._style(instruction)
        language = "ar" if instruction.language == "ar" else "en"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "text": instruction.text,
            "language": language,
            "exaggeration": round(exaggeration, 3),
            "cfg_weight": round(cfg, 3),
            "temperature": round(temperature, 3),
            "out": str(out_path),
        }
        timeout_s = float(os.environ.get("JARVIS_CHATTERBOX_TIMEOUT", "1800"))
        started = time.perf_counter()
        try:
            reply = self._request(payload, timeout_s)
        except Exception as exc:
            return AudioResult(
                None, "chatterbox", 24000, 0.0, time.perf_counter() - started, ok=False, error=str(exc)[:300]
            )
        latency = time.perf_counter() - started
        if not reply.get("ok"):
            return AudioResult(None, "chatterbox", 24000, 0.0, latency, ok=False, error=str(reply.get("error"))[:300])
        if not out_path.exists():
            return AudioResult(None, "chatterbox", 24000, 0.0, latency, ok=False, error="worker wrote no audio")

        limitations = [
            "chatterbox accent comes from reference audio; without one, en-GB and en-US share a base voice",
            "chatterbox exposes no speed or pitch controls; those fields were ignored",
            "CPU generation is far slower than real time (see docs/jarvis/benchmark.md)",
        ]
        if instruction.emotion.behaviors:
            limitations.append("chatterbox does not expose reliable laughter or nonverbal events; none were synthesised")
        return AudioResult(
            path=out_path,
            engine="chatterbox",
            sample_rate=int(reply.get("sample_rate") or 24000),
            duration_s=float(reply.get("duration_s") or 0.0),
            latency_s=latency,
            applied=[
                f"exaggeration={exaggeration:.3f}",
                f"cfg_weight={cfg:.3f}",
                f"temperature={temperature:.3f}",
                f"language_id={language}",
            ],
            limitations=limitations,
        )


if __name__ == "__main__":  # manual smoke test
    engine = ChatterboxEngine()
    print(engine.available())
    engine.close()
