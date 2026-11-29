"""Chatterbox adapter: protocol, style mapping and honest failure paths.

These tests do not load the real model (that needs a multi-GB checkpoint and
minutes of CPU). They exercise the parts that actually break in practice: the
worker protocol, stray output from the model, and the availability contract.
"""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest

from jarvis.emotions.model import EmotionState
from jarvis.emotions.taxonomy import DeliveryStyle, Emotion, VocalBehavior
from jarvis.voice.engines.base import Capabilities, CostClass, EmotionControl, EngineInfo, TTSEngine
from jarvis.voice.engines.chatterbox import ChatterboxEngine
from jarvis.voice.instruction import VoiceInstruction, build_instruction
from jarvis.voice.languages import profile_for
from jarvis.voice.router import NoEngineAvailable, VoiceRouter

FAKE_WORKER = textwrap.dedent(
    """
    import json, sys, wave
    print("chatterbox startup banner on stdout")
    for line in sys.stdin:
        req = json.loads(line)
        with wave.open(req["out"], "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes(b"\\x00\\x00" * 2400)
        print("progress noise")
        print(json.dumps({"id": req.get("id"), "ok": True, "sample_rate": 24000,
                          "duration_s": 0.1, "gen_s": 0.01}), flush=True)
    """
)

FAILING_WORKER = "import sys\nsys.exit(3)\n"


def _engine(tmp_path: Path, script: str) -> ChatterboxEngine:
    path = tmp_path / "worker.py"
    path.write_text(script)
    engine = ChatterboxEngine(python=sys.executable, script=path)
    engine.available = lambda: (True, "fake worker")  # type: ignore[method-assign]
    return engine


def _instruction(language: str, emotion: Emotion, intensity: float, behaviors=()) -> VoiceInstruction:
    state = EmotionState(
        emotion=emotion, intensity=intensity, style=DeliveryStyle.CONVERSATIONAL, behaviors=behaviors, language=language
    )
    return build_instruction("نص تجريبي" if language == "ar" else "test text", state, profile_for(language))


def test_protocol_survives_stray_output(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_CHATTERBOX_TIMEOUT", "30")
    engine = _engine(tmp_path, FAKE_WORKER)
    try:
        result = engine.synthesize(_instruction("ar", Emotion.WARM, 0.5), tmp_path / "out.wav")
    finally:
        engine.close()
    assert result.ok, result.error
    assert result.engine == "chatterbox"
    assert result.sample_rate == 24000
    assert (tmp_path / "out.wav").exists()


def test_dead_worker_fails_without_hanging(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_CHATTERBOX_TIMEOUT", "2")
    engine = _engine(tmp_path, FAILING_WORKER)
    try:
        result = engine.synthesize(_instruction("en-GB", Emotion.WARM, 0.5), tmp_path / "out.wav")
    finally:
        engine.close()
    assert result.ok is False
    assert result.path is None
    assert result.error


def test_unconfigured_engine_reports_what_is_missing(monkeypatch):
    monkeypatch.delenv("JARVIS_CHATTERBOX_PYTHON", raising=False)
    ok, why = ChatterboxEngine().available()
    assert ok is False
    assert "JARVIS_CHATTERBOX_PYTHON" in why


def test_exaggeration_is_capped_and_scales_with_intensity():
    engine = ChatterboxEngine()
    calm = engine._style(_instruction("en-GB", Emotion.CALM, 0.2))
    excited_low = engine._style(_instruction("en-GB", Emotion.EXCITED, 0.3))
    excited_high = engine._style(_instruction("en-GB", Emotion.EXCITED, 1.0))
    assert calm[0] < excited_low[0] <= excited_high[0]
    assert excited_high[0] <= 0.75, "measured degeneration above 0.75"


def test_nonverbal_events_are_reported_as_limitations(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_CHATTERBOX_TIMEOUT", "30")
    engine = _engine(tmp_path, FAKE_WORKER)
    instruction = _instruction("en-GB", Emotion.PLAYFUL, 0.8, behaviors=(VocalBehavior.CHUCKLE_SHORT,))
    try:
        result = engine.synthesize(instruction, tmp_path / "out.wav")
    finally:
        engine.close()
    assert result.ok
    assert any("laughter" in limitation for limitation in result.limitations)
    assert not any("chuckle" in applied for applied in result.applied)


class _Stub(TTSEngine):
    def __init__(self, name: str, available: bool, emotion_control: EmotionControl) -> None:
        self.info = EngineInfo(
            name=name,
            repo="stub",
            summary="stub engine",
            capabilities=Capabilities(
                languages=frozenset({"ar", "en"}),
                emotion_control=emotion_control,
                verified=True,
                cost=CostClass.FREE_LOCAL,
                commercial_use=True,
            ),
        )
        self._available = available

    def available(self) -> tuple[bool, str]:
        return self._available, "stub"

    def synthesize(self, instruction, out_path):  # pragma: no cover - not used
        raise NotImplementedError


def _router() -> VoiceRouter:
    return VoiceRouter(
        {
            "piper": _Stub("piper", True, EmotionControl.NONE),
            "chatterbox": _Stub("chatterbox", True, EmotionControl.EXAGGERATION),
        }
    )


def test_engine_pin_is_honoured(monkeypatch):
    monkeypatch.setenv("JARVIS_VOICE_ENGINE", "piper")
    selection = _router().select("ar")
    assert selection.engine.info.name == "piper"


def test_unknown_engine_pin_does_not_silently_fall_back(monkeypatch):
    monkeypatch.setenv("JARVIS_VOICE_ENGINE", "does-not-exist")
    with pytest.raises(NoEngineAvailable):
        _router().select("ar")


def test_without_pin_the_expressive_engine_wins(monkeypatch):
    monkeypatch.delenv("JARVIS_VOICE_ENGINE", raising=False)
    assert _router().select("ar").engine.info.name == "chatterbox"
