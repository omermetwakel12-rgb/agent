"""Catalogue of open-source voice engines with declared capabilities.

The declarations below come from each project's documentation. They are not
benchmark results: ``verified`` stays false until the engine has actually been
run on the standard sentences in this repository and listened to by a human.
"""

from __future__ import annotations

from .base import Capabilities, CostClass, EmotionControl, EngineInfo, TTSEngine
from .declared import DeclaredEngine
from .piper import PiperEngine


class ChatterboxEngine(DeclaredEngine):
    python_module = "chatterbox"

    info = EngineInfo(
        name="chatterbox",
        repo="https://github.com/resemble-ai/chatterbox",
        summary=(
            "Resemble AI TTS with an emotion-exaggeration control and reference-audio cloning. "
            "The multilingual checkpoint advertises Arabic; dialect quality is unmeasured here."
        ),
        capabilities=Capabilities(
            languages=frozenset({"en", "ar", "fr", "de", "es", "it", "pt", "hi", "ja", "ko", "zh"}),
            dialects=frozenset({"en-GB", "en-US", "ar-MSA", "ar-EG"}),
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
            hardware="gpu-recommended",
            cost=CostClass.FREE_LOCAL,
            verified=False,
            verified_note="declared from upstream docs; not run here (GPU + multi-GB weights)",
        ),
        install_hint="pip install chatterbox-tts (needs torch; multilingual checkpoint for Arabic)",
    )


class VoxCPMEngine(DeclaredEngine):
    python_module = "voxcpm"

    info = EngineInfo(
        name="voxcpm",
        repo="https://github.com/OpenBMB/VoxCPM",
        summary="Tokeniser-free diffusion TTS with reference-audio prompting. Documented for Chinese and English.",
        capabilities=Capabilities(
            languages=frozenset({"zh", "en"}),
            dialects=frozenset({"en-GB", "en-US"}),
            emotion_control=EmotionControl.REFERENCE_AUDIO,
            supports_voice_cloning=True,
            sample_rate=16000,
            license="Apache-2.0",
            commercial_use=True,
            hardware="gpu-recommended",
            cost=CostClass.FREE_LOCAL,
            verified=False,
            verified_note="no documented Arabic checkpoint at time of writing; not selected for Arabic",
        ),
        install_hint="pip install voxcpm (needs torch + model download)",
    )


class SherpaOnnxEngine(DeclaredEngine):
    python_module = "sherpa_onnx"

    info = EngineInfo(
        name="sherpa-onnx",
        repo="https://github.com/k2-fsa/sherpa-onnx",
        summary=(
            "On-device runtime for VITS/Piper/Kokoro-family models with streaming ASR and TTS. "
            "Language coverage depends entirely on the model you load."
        ),
        capabilities=Capabilities(
            languages=frozenset({"ar", "en", "zh", "de", "es", "fr", "ko", "ja"}),
            dialects=frozenset({"en-GB", "en-US", "ar-MSA"}),
            emotion_control=EmotionControl.NONE,
            supports_streaming=True,
            sample_rate=22050,
            license="Apache-2.0",
            commercial_use=True,
            hardware="cpu",
            cost=CostClass.FREE_LOCAL,
            verified=False,
            verified_note="declared; model-dependent",
        ),
        install_hint="pip install sherpa-onnx, then point it at a model directory",
    )


class OpenVoiceEngine(DeclaredEngine):
    python_module = "openvoice"

    info = EngineInfo(
        name="openvoice",
        repo="https://github.com/myshell-ai/OpenVoice",
        summary=(
            "Voice conversion / tone-colour cloning layer. It is not a text-to-speech engine on its own: "
            "it must post-process audio from a base TTS."
        ),
        capabilities=Capabilities(
            languages=frozenset(),
            dialects=frozenset(),
            emotion_control=EmotionControl.REFERENCE_AUDIO,
            supports_voice_cloning=True,
            sample_rate=22050,
            license="MIT (V2)",
            commercial_use=True,
            hardware="cpu",
            cost=CostClass.FREE_LOCAL,
            verified=False,
            verified_note="not a standalone TTS; excluded from per-language selection",
        ),
        install_hint="pip install git+https://github.com/myshell-ai/OpenVoice",
    )


class CoquiEngine(DeclaredEngine):
    python_module = "TTS"

    info = EngineInfo(
        name="coqui",
        repo="https://github.com/coqui-ai/TTS",
        summary=(
            "XTTS v2 is multilingual including Arabic and clones from a reference clip. "
            "The XTTS weights are CPML: non-commercial only."
        ),
        capabilities=Capabilities(
            languages=frozenset({"ar", "en", "fr", "de", "es", "it", "pt", "pl", "tr", "ru", "nl", "cs", "zh", "ja", "ko", "hu"}),
            dialects=frozenset({"en-GB", "en-US", "ar-MSA"}),
            emotion_control=EmotionControl.REFERENCE_AUDIO,
            supports_voice_cloning=True,
            supports_streaming=True,
            sample_rate=24000,
            license="MPL-2.0 engine; XTTS weights CPML (non-commercial)",
            commercial_use=False,
            hardware="gpu-recommended",
            cost=CostClass.FREE_LOCAL,
            verified=False,
            verified_note="declared; CPML weights block commercial use",
        ),
        install_hint="pip install TTS (coqui-tts fork is maintained)",
    )


ENGINES: dict[str, TTSEngine] = {
    "piper": PiperEngine(),
    "chatterbox": ChatterboxEngine(),
    "voxcpm": VoxCPMEngine(),
    "sherpa-onnx": SherpaOnnxEngine(),
    "openvoice": OpenVoiceEngine(),
    "coqui": CoquiEngine(),
}


def get_engine(name: str) -> TTSEngine:
    try:
        return ENGINES[name]
    except KeyError as exc:
        raise KeyError(f"unknown engine '{name}'; known: {sorted(ENGINES)}") from exc


def describe_all() -> list[dict]:
    return [e.info.to_dict() for e in ENGINES.values()]


def installed() -> dict[str, str]:
    out: dict[str, str] = {}
    for name, engine in ENGINES.items():
        ok, why = engine.available()
        if ok:
            out[name] = why
    return out
