"""Engine adapter contract and honest capability declarations.

Every adapter states what it can actually do. A control that the model cannot
honour is never reported as applied; the router records it as a limitation
instead. This is the mechanism that keeps the system from pretending a numeric
"emotion" slider produces emotional speech.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from ..instruction import VoiceInstruction


class CostClass(str, Enum):
    FREE_LOCAL = "free_local"
    FREE_CLOUD_QUOTA = "free_cloud_quota"
    PAID = "paid"


class EmotionControl(str, Enum):
    NONE = "none"
    STYLE_PROMPT = "style_prompt"
    EXAGGERATION = "exaggeration"
    REFERENCE_AUDIO = "reference_audio"
    NATIVE_TAGS = "native_tags"


@dataclass(frozen=True)
class Capabilities:
    languages: frozenset[str] = frozenset()
    dialects: frozenset[str] = frozenset()
    emotion_control: EmotionControl = EmotionControl.NONE
    supports_laughter: bool = False
    supports_nonverbal: bool = False
    supports_speed: bool = False
    supports_pitch: bool = False
    supports_streaming: bool = False
    supports_voice_cloning: bool = False
    sample_rate: int = 22050
    license: str = "unknown"
    commercial_use: bool = False
    hardware: str = "cpu"
    cost: CostClass = CostClass.FREE_LOCAL
    verified: bool = False
    verified_note: str = "not measured in this repository yet"


@dataclass(frozen=True)
class EngineInfo:
    name: str
    repo: str
    summary: str
    capabilities: Capabilities
    install_hint: str = ""

    def to_dict(self) -> dict:
        c = self.capabilities
        return {
            "name": self.name,
            "repo": self.repo,
            "summary": self.summary,
            "languages": sorted(c.languages),
            "dialects": sorted(c.dialects),
            "emotion_control": c.emotion_control.value,
            "laughter": c.supports_laughter,
            "nonverbal": c.supports_nonverbal,
            "speed": c.supports_speed,
            "pitch": c.supports_pitch,
            "streaming": c.supports_streaming,
            "cloning": c.supports_voice_cloning,
            "sample_rate": c.sample_rate,
            "license": c.license,
            "commercial_use": c.commercial_use,
            "hardware": c.hardware,
            "cost": c.cost.value,
            "verified": c.verified,
            "verified_note": c.verified_note,
            "install_hint": self.install_hint,
        }


@dataclass
class AudioResult:
    path: Path | None
    engine: str
    sample_rate: int
    duration_s: float
    latency_s: float
    applied: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    ok: bool = True
    error: str = ""


class TTSEngine:
    """Base adapter. Subclasses implement ``available`` and ``synthesize``."""

    info: EngineInfo

    def available(self) -> tuple[bool, str]:
        raise NotImplementedError

    def synthesize(self, instruction: VoiceInstruction, out_path: Path) -> AudioResult:
        raise NotImplementedError

    def supports_language(self, key: str) -> bool:
        return key in self.info.capabilities.languages or key.split("-")[0] in self.info.capabilities.languages
