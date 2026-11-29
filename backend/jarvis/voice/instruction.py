"""Structured voice instruction: everything the synthesizer needs to perform.

The instruction is the contract between the emotional engine, the language
profiles, the engine adapters and the Android client. It is JSON-serialisable
so the phone can render the same performance the backend planned.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..emotions.model import EmotionState
from ..emotions.taxonomy import DeliveryStyle, VocalBehavior, behavior_kind
from .languages import LanguageProfile, segment_by_language

_SENTENCE_END = re.compile(r"(?<=[.!?؟۔])\s+")
_CLAUSE_END = re.compile(r"(?<=[،,;؛:])\s+")

STYLE_SPEED = {
    DeliveryStyle.CONVERSATIONAL: 1.0,
    DeliveryStyle.WARM_FRIENDLY: 0.98,
    DeliveryStyle.PROFESSIONAL: 1.0,
    DeliveryStyle.PLAYFUL: 1.04,
    DeliveryStyle.CINEMATIC: 0.90,
    DeliveryStyle.CALM_REASSURING: 0.93,
    DeliveryStyle.ENERGETIC: 1.08,
    DeliveryStyle.SERIOUS_FOCUSED: 0.96,
    DeliveryStyle.WHISPERED: 0.92,
    DeliveryStyle.STORYTELLING: 0.94,
}

STYLE_PAUSE_MULTIPLIER = {
    DeliveryStyle.CINEMATIC: 1.7,
    DeliveryStyle.STORYTELLING: 1.4,
    DeliveryStyle.WHISPERED: 1.25,
    DeliveryStyle.CALM_REASSURING: 1.15,
    DeliveryStyle.ENERGETIC: 0.85,
    DeliveryStyle.PLAYFUL: 0.9,
}


@dataclass(frozen=True)
class Segment:
    index: int
    text: str
    language: str

    def to_dict(self) -> dict:
        return {"index": self.index, "text": self.text, "language": self.language}


@dataclass(frozen=True)
class Pause:
    after_segment: int
    ms: int
    kind: str

    def to_dict(self) -> dict:
        return {"after_segment": self.after_segment, "ms": self.ms, "kind": self.kind}


@dataclass(frozen=True)
class VocalEvent:
    behavior: VocalBehavior
    at_segment: int
    position: str
    intensity: float = 0.6

    def to_dict(self) -> dict:
        return {
            "behavior": self.behavior.value,
            "kind": behavior_kind(self.behavior),
            "at_segment": self.at_segment,
            "position": self.position,
            "intensity": round(self.intensity, 3),
        }


@dataclass
class VoiceInstruction:
    language: str
    accent: str
    voice_id: str
    emotion: EmotionState
    segments: list[Segment]
    pauses: list[Pause]
    events: list[VocalEvent]
    speed: float
    pitch_semitones: float
    prosody: dict
    engine: str | None = None
    engine_params: dict = field(default_factory=dict)
    dialect: str | None = None
    limitations: list[str] = field(default_factory=list)
    emphasis: list[int] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(s.text for s in self.segments)

    def to_dict(self) -> dict:
        return {
            "language": self.language,
            "accent": self.accent,
            "dialect": self.dialect,
            "voice_id": self.voice_id,
            "engine": self.engine,
            "speed": round(self.speed, 3),
            "pitch_semitones": round(self.pitch_semitones, 3),
            "prosody": self.prosody,
            "emotion": self.emotion.to_dict(),
            "segments": [s.to_dict() for s in self.segments],
            "pauses": [p.to_dict() for p in self.pauses],
            "events": [e.to_dict() for e in self.events],
            "emphasis": self.emphasis,
            "engine_params": self.engine_params,
            "limitations": self.limitations,
        }


def split_sentences(text: str) -> list[str]:
    text = text.strip()
    if not text:
        return []
    parts: list[str] = []
    for sentence in _SENTENCE_END.split(text):
        for clause in _CLAUSE_END.split(sentence):
            clause = clause.strip()
            if clause:
                parts.append(clause)
    return parts


def _emphasis_positions(parts: list[str], style: DeliveryStyle) -> list[int]:
    if style not in {DeliveryStyle.CINEMATIC, DeliveryStyle.STORYTELLING, DeliveryStyle.SERIOUS_FOCUSED}:
        return []
    # Heuristic: emphasise the longest content-bearing clause of a short script.
    if not parts:
        return []
    longest = max(range(len(parts)), key=lambda i: len(parts[i].split()))
    return [longest]


def build_instruction(
    text: str,
    emotion: EmotionState,
    profile: LanguageProfile,
    *,
    voice_id: str | None = None,
    dialect: str | None = None,
    style: DeliveryStyle | None = None,
) -> VoiceInstruction:
    style = style or emotion.style
    affect = emotion.affect()

    raw = split_sentences(text)
    if not raw:
        raw = [text.strip()]

    segments: list[Segment] = []
    for part in raw:
        for chunk, lang in segment_by_language(part, fallback=profile.key):
            segments.append(Segment(index=len(segments), text=chunk.strip(), language=lang))
    segments = [s for s in segments if s.text] or [Segment(0, text.strip(), profile.key)]
    segments = [Segment(i, s.text, s.language) for i, s in enumerate(segments)]

    mult = STYLE_PAUSE_MULTIPLIER.get(style, 1.0)
    pauses: list[Pause] = []
    for seg in segments[:-1]:
        tail = seg.text.rstrip()
        if tail.endswith(("...", "…")):
            ms, kind = int(profile.ellipsis_pause_ms * mult), "ellipsis"
        elif tail.endswith((".", "!", "?", "؟", "۔")):
            ms, kind = int(profile.sentence_pause_ms * mult), "sentence"
        else:
            ms, kind = int(profile.clause_pause_ms * mult), "clause"
        pauses.append(Pause(after_segment=seg.index, ms=ms, kind=kind))

    events: list[VocalEvent] = []
    for b in emotion.behaviors:
        kind = behavior_kind(b)
        if kind == "laughter":
            position, at = "before", 0
        elif kind in {"sigh", "gasp", "hum"}:
            position, at = "before", 0
        elif kind == "whisper":
            position, at = "global", 0
        else:
            position, at = "after", max(0, len(segments) - 1)
        events.append(VocalEvent(behavior=b, at_segment=at, position=position, intensity=emotion.intensity))

    speed = round(affect["pace"] / 0.5 * STYLE_SPEED.get(style, 1.0) * 0.5 + 0.5 * STYLE_SPEED.get(style, 1.0), 3)
    speed = max(0.6, min(1.5, speed))
    pitch = float(affect["pitch_semitones"])
    if style is DeliveryStyle.WHISPERED:
        pitch -= 1.0

    prosody = {
        "energy": affect["energy"],
        "valence": affect["valence"],
        "arousal": affect["arousal"],
        "dominance": affect["dominance"],
        "pause_density": affect["pause_density"],
        "style": style.value,
        "terminal_contour": "falling" if style in {DeliveryStyle.SERIOUS_FOCUSED, DeliveryStyle.PROFESSIONAL} else "natural",
    }

    return VoiceInstruction(
        language=profile.language,
        accent=profile.accent,
        voice_id=voice_id or f"jarvis-{profile.key}-default",
        emotion=emotion,
        segments=segments,
        pauses=pauses,
        events=events,
        speed=speed,
        pitch_semitones=pitch,
        prosody=prosody,
        dialect=dialect or profile.default_dialect,
        emphasis=_emphasis_positions([s.text for s in segments], style),
    )
