"""Language-independent emotional state representation."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from .taxonomy import EMOTION_PROFILES, AffectProfile, DeliveryStyle, Emotion, VocalBehavior


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


@dataclass(frozen=True)
class EmotionState:
    """What the assistant feels about its next utterance.

    ``intensity`` scales the affect profile; ``behaviors`` are nonverbal events
    the voice layer may realise if the selected engine supports them.
    """

    emotion: Emotion = Emotion.NEUTRAL
    intensity: float = 0.4
    style: DeliveryStyle = DeliveryStyle.CONVERSATIONAL
    behaviors: tuple[VocalBehavior, ...] = ()
    language: str = "en"
    rationale: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "intensity", _clamp(self.intensity))

    @property
    def profile(self) -> AffectProfile:
        return EMOTION_PROFILES[self.emotion]

    def affect(self) -> dict[str, float]:
        """Scale the profile by intensity around a neutral midpoint."""
        p = self.profile
        k = self.intensity
        return {
            "valence": round(p.valence * k, 3),
            "arousal": round(p.arousal * k, 3),
            "dominance": round(p.dominance * k, 3),
            "energy": round(p.energy * k, 3),
            "pace": round(p.pace, 3),
            "pitch_semitones": round(p.pitch_semitones * k, 3),
            "pause_density": round(p.pause_density, 3),
        }

    def with_intensity(self, intensity: float) -> "EmotionState":
        return replace(self, intensity=_clamp(intensity))

    def to_dict(self) -> dict:
        return {
            "emotion": self.emotion.value,
            "intensity": round(self.intensity, 3),
            "style": self.style.value,
            "behaviors": [b.value for b in self.behaviors],
            "language": self.language,
            "rationale": self.rationale,
            "affect": self.affect(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "EmotionState":
        return cls(
            emotion=Emotion(data.get("emotion", "neutral")),
            intensity=float(data.get("intensity", 0.4)),
            style=DeliveryStyle(data.get("style", "conversational")),
            behaviors=tuple(VocalBehavior(b) for b in data.get("behaviors", ())),
            language=data.get("language", "en"),
            rationale=data.get("rationale", ""),
        )


@dataclass
class EmotionalHistory:
    """Tracks recent decisions so reactions do not become a tic."""

    entries: list[tuple[int, EmotionState]] = field(default_factory=list)
    last_laughter_turn: int = -100

    def record(self, turn_index: int, state: EmotionState) -> None:
        self.entries.append((turn_index, state))
        if any(b.value.startswith(("laugh", "chuckle", "giggle", "exhale_amused")) for b in state.behaviors):
            self.last_laughter_turn = turn_index

    def recent_emotions(self, n: int = 5) -> tuple[Emotion, ...]:
        return tuple(s.emotion for _, s in self.entries[-n:])

    def laughter_allowed(self, turn_index: int, cooldown_turns: int = 3) -> bool:
        return turn_index - self.last_laughter_turn >= cooldown_turns
