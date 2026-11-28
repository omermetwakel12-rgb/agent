"""Language-independent emotion taxonomy and vocal behaviour catalogue.

The taxonomy is deliberately language-agnostic: an emotion is described by
continuous affect dimensions plus a small set of intended vocal behaviours.
Realisation into audible speech happens in :mod:`jarvis.voice`, where each
engine adapter declares which controls it can actually honour.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Emotion(str, Enum):
    NEUTRAL = "neutral"
    WARM = "warm"
    FRIENDLY = "friendly"
    CONFIDENT = "confident"
    EXCITED = "excited"
    CURIOUS = "curious"
    SURPRISED = "surprised"
    EMPATHETIC = "empathetic"
    REASSURING = "reassuring"
    CONCERNED = "concerned"
    SERIOUS = "serious"
    URGENT = "urgent"
    CALM = "calm"
    THOUGHTFUL = "thoughtful"
    SATISFIED = "satisfied"
    PLAYFUL = "playful"


class DeliveryStyle(str, Enum):
    """Selectable delivery styles. One personality, several registers."""

    CONVERSATIONAL = "conversational"
    WARM_FRIENDLY = "warm_friendly"
    PROFESSIONAL = "professional"
    PLAYFUL = "playful"
    CINEMATIC = "cinematic"
    CALM_REASSURING = "calm_reassuring"
    ENERGETIC = "energetic"
    SERIOUS_FOCUSED = "serious_focused"
    WHISPERED = "whispered"
    STORYTELLING = "storytelling"


class VocalBehavior(str, Enum):
    """Nonverbal vocal events. Emitted only when the engine can render them."""

    CHUCKLE_SHORT = "chuckle_short"
    CHUCKLE_SOFT = "chuckle_soft"
    LAUGH_WARM = "laugh_warm"
    GIGGLE_BRIEF = "giggle_brief"
    LAUGH_PLAYFUL = "laugh_playful"
    LAUGH_SUPPRESSED = "laugh_suppressed"
    LAUGH_WHILE_SPEAKING = "laugh_while_speaking"
    EXHALE_AMUSED = "exhale_amused"
    SIGH = "sigh"
    GASP_SOFT = "gasp_soft"
    BREATH_SURPRISED = "breath_surprised"
    HUM_THOUGHTFUL = "hum_thoughtful"
    ACK_GENTLE = "ack_gentle"
    BREATH_NATURAL = "breath_natural"
    WHISPER = "whisper"


LAUGHTER_BEHAVIORS: frozenset[VocalBehavior] = frozenset(
    {
        VocalBehavior.CHUCKLE_SHORT,
        VocalBehavior.CHUCKLE_SOFT,
        VocalBehavior.LAUGH_WARM,
        VocalBehavior.GIGGLE_BRIEF,
        VocalBehavior.LAUGH_PLAYFUL,
        VocalBehavior.LAUGH_SUPPRESSED,
        VocalBehavior.LAUGH_WHILE_SPEAKING,
        VocalBehavior.EXHALE_AMUSED,
    }
)


@dataclass(frozen=True)
class AffectProfile:
    """Continuous description of an emotion, independent of any language.

    ``valence`` is pleasantness, ``arousal`` activation, ``dominance``
    perceived control. Values are in ``[-1, 1]`` except energy/pace which are
    ``[0, 1]``.
    """

    valence: float
    arousal: float
    dominance: float
    energy: float
    pace: float
    pitch_semitones: float
    pause_density: float
    default_style: DeliveryStyle
    behaviors: tuple[VocalBehavior, ...] = ()
    expressive: bool = True


EMOTION_PROFILES: dict[Emotion, AffectProfile] = {
    Emotion.NEUTRAL: AffectProfile(0.0, 0.30, 0.20, 0.40, 0.50, 0.0, 0.30, DeliveryStyle.CONVERSATIONAL),
    Emotion.WARM: AffectProfile(0.55, 0.35, 0.35, 0.45, 0.46, -0.4, 0.35, DeliveryStyle.WARM_FRIENDLY),
    Emotion.FRIENDLY: AffectProfile(0.60, 0.45, 0.40, 0.55, 0.52, 0.3, 0.30, DeliveryStyle.WARM_FRIENDLY),
    Emotion.CONFIDENT: AffectProfile(0.35, 0.45, 0.70, 0.60, 0.50, -0.2, 0.25, DeliveryStyle.PROFESSIONAL),
    Emotion.EXCITED: AffectProfile(0.75, 0.85, 0.50, 0.90, 0.66, 1.6, 0.15, DeliveryStyle.ENERGETIC),
    Emotion.CURIOUS: AffectProfile(0.30, 0.55, 0.30, 0.55, 0.54, 0.8, 0.35, DeliveryStyle.CONVERSATIONAL),
    Emotion.SURPRISED: AffectProfile(0.20, 0.80, 0.25, 0.70, 0.60, 1.8, 0.30, DeliveryStyle.CONVERSATIONAL),
    Emotion.EMPATHETIC: AffectProfile(-0.15, 0.25, 0.20, 0.35, 0.40, -1.0, 0.45, DeliveryStyle.CALM_REASSURING),
    Emotion.REASSURING: AffectProfile(0.35, 0.25, 0.50, 0.35, 0.40, -0.8, 0.40, DeliveryStyle.CALM_REASSURING),
    Emotion.CONCERNED: AffectProfile(-0.45, 0.45, 0.25, 0.45, 0.44, -0.6, 0.35, DeliveryStyle.SERIOUS_FOCUSED),
    Emotion.SERIOUS: AffectProfile(-0.20, 0.35, 0.60, 0.45, 0.42, -0.9, 0.30, DeliveryStyle.SERIOUS_FOCUSED),
    Emotion.URGENT: AffectProfile(-0.30, 0.80, 0.70, 0.80, 0.68, 0.4, 0.10, DeliveryStyle.PROFESSIONAL),
    Emotion.CALM: AffectProfile(0.20, 0.15, 0.45, 0.25, 0.38, -0.5, 0.40, DeliveryStyle.CALM_REASSURING),
    Emotion.THOUGHTFUL: AffectProfile(0.10, 0.25, 0.30, 0.30, 0.36, -0.3, 0.55, DeliveryStyle.CONVERSATIONAL),
    Emotion.SATISFIED: AffectProfile(0.65, 0.40, 0.55, 0.50, 0.44, -0.1, 0.35, DeliveryStyle.WARM_FRIENDLY),
    Emotion.PLAYFUL: AffectProfile(0.70, 0.65, 0.45, 0.70, 0.60, 1.0, 0.25, DeliveryStyle.PLAYFUL),
}


def behavior_kind(behavior: VocalBehavior) -> str:
    """Classify a nonverbal event for engine routing."""
    if behavior in LAUGHTER_BEHAVIORS:
        return "laughter"
    if behavior in {VocalBehavior.SIGH, VocalBehavior.EXHALE_AMUSED}:
        return "exhale"
    if behavior in {VocalBehavior.GASP_SOFT, VocalBehavior.BREATH_SURPRISED}:
        return "gasp"
    if behavior is VocalBehavior.WHISPER:
        return "whisper"
    if behavior is VocalBehavior.HUM_THOUGHTFUL:
        return "hum"
    return "acknowledgment"
