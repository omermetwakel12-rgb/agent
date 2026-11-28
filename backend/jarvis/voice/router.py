"""Hybrid engine routing: the best available engine per language, honestly.

Selection respects three constraints in order: the engine must declare the
language, the zero-cost policy must allow it, and it must actually be installed
when audio is requested. Unsupported expressive controls are reported as
limitations instead of being silently ignored.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from ..emotions.model import EmotionState
from ..emotions.taxonomy import Emotion
from .engines.base import CostClass, EmotionControl, TTSEngine
from .engines.catalog import ENGINES
from .instruction import VoiceInstruction, build_instruction
from .languages import LanguageProfile, profile_for, resolve_profile

# Ordered preference per profile key. Different languages may end up on
# different engines; that hybrid is intentional.
PREFERENCES: dict[str, tuple[str, ...]] = {
    "ar": ("chatterbox", "coqui", "piper", "sherpa-onnx"),
    "en-GB": ("chatterbox", "piper", "sherpa-onnx", "coqui"),
    "en-US": ("chatterbox", "piper", "sherpa-onnx", "coqui"),
}


@dataclass(frozen=True)
class Selection:
    engine: TTSEngine
    reason: str
    downgrades: tuple[str, ...] = ()


class NoEngineAvailable(RuntimeError):
    pass


class VoiceRouter:
    def __init__(self, engines: dict[str, TTSEngine] | None = None) -> None:
        self.engines = engines or ENGINES

    def _allowed(self, engine: TTSEngine, *, allow_paid: bool, commercial_only: bool) -> tuple[bool, str]:
        caps = engine.info.capabilities
        if caps.cost is CostClass.PAID and not allow_paid:
            return False, "paid engine blocked by zero-cost policy"
        if commercial_only and not caps.commercial_use:
            return False, "license is not commercial-use"
        return True, ""

    def select(
        self,
        profile_key: str,
        *,
        dialect: str | None = None,
        require_available: bool = True,
        allow_paid: bool = False,
        commercial_only: bool = False,
        prefer_emotion: bool = True,
    ) -> Selection:
        profile = profile_for(profile_key)
        preferred = PREFERENCES.get(profile.key, PREFERENCES["en-US"])
        order = (*preferred, *[n for n in self.engines if n not in preferred])
        pinned = os.environ.get("JARVIS_VOICE_ENGINE", "").strip()
        if pinned:
            # An explicit pin is a promise: never fall back to another engine
            # silently, because the user chose this one for a reason.
            if pinned not in self.engines:
                raise NoEngineAvailable(f"JARVIS_VOICE_ENGINE={pinned} is not in the catalogue: {sorted(self.engines)}")
            order = (pinned,)
        rejected: list[str] = []
        candidates: list[tuple[bool, bool, bool, str, TTSEngine]] = []
        for name in order:
            engine = self.engines.get(name)
            if engine is None:
                rejected.append(f"{name}: not in catalogue")
                continue
            if not engine.supports_language(profile.key):
                rejected.append(f"{name}: no {profile.key} support")
                continue
            ok, why = self._allowed(engine, allow_paid=allow_paid, commercial_only=commercial_only)
            if not ok:
                rejected.append(f"{name}: {why}")
                continue
            available, availability_note = engine.available()
            if require_available and not available:
                rejected.append(f"{name}: {availability_note}")
                continue
            caps = engine.info.capabilities
            candidates.append((available, caps.verified, caps.emotion_control is not EmotionControl.NONE, name, engine))

        if not candidates:
            raise NoEngineAvailable(
                f"no engine for {profile.key}. " + "; ".join(rejected)
            )

        def rank(c: tuple[bool, bool, bool, str, TTSEngine]) -> tuple[int, int, int]:
            return (int(c[0]), int(c[1]), int(c[2]))

        if prefer_emotion:
            # An unverified, uninstalled expressive engine must not outrank a
            # verified one: that would be a claim we cannot back with audio.
            pool = [c for c in candidates if c[2] and (c[0] or c[1])]
            if pool:
                chosen = max(pool, key=rank)
                return Selection(
                    chosen[4],
                    f"{chosen[3]} chosen for {profile.key}: expressive controls available"
                    + ("" if chosen[0] else " (install to synthesise)"),
                )

        chosen = max(candidates, key=rank)
        downgrades = tuple(rejected) if not chosen[1] else ()
        return Selection(
            chosen[4],
            f"{chosen[3]} chosen for {profile.key}: "
            + ("installed" if chosen[0] else "best declared engine (not installed)")
            + ("" if chosen[1] else "; capability not verified here"),
            downgrades,
        )

    def route(
        self,
        text: str,
        emotion: EmotionState,
        *,
        language: str | None = None,
        accent: str | None = None,
        dialect: str | None = None,
        voice_id: str | None = None,
        require_available: bool = True,
        allow_paid: bool = False,
        commercial_only: bool = False,
    ) -> VoiceInstruction:
        profile = resolve_profile(language, accent)
        selection = self.select(
            profile.key,
            dialect=dialect,
            require_available=require_available,
            allow_paid=allow_paid,
            commercial_only=commercial_only,
        )
        instruction = build_instruction(
            text,
            emotion,
            profile,
            voice_id=voice_id,
            dialect=dialect,
        )
        return self.realize(instruction, selection.engine, profile)

    def realize(self, instruction: VoiceInstruction, engine: TTSEngine, profile: LanguageProfile) -> VoiceInstruction:
        caps = engine.info.capabilities
        instruction.engine = engine.info.name
        params: dict = {}
        limits: list[str] = []

        if caps.supports_speed:
            params["length_scale"] = round(1.0 / max(0.5, min(1.6, instruction.speed)), 4)
        else:
            limits.append("engine has no rate control; speed guidance ignored")

        if caps.emotion_control is EmotionControl.EXAGGERATION:
            params["exaggeration"] = round(0.45 + 0.45 * instruction.prosody["arousal"], 3)
        elif caps.emotion_control is EmotionControl.REFERENCE_AUDIO:
            params["reference_audio"] = instruction.voice_id
        elif caps.emotion_control is EmotionControl.STYLE_PROMPT:
            params["style_prompt"] = (
                f"{instruction.emotion.emotion.value}, intensity {instruction.emotion.intensity:.2f}, "
                f"{instruction.prosody['style']}"
            )
        else:
            if instruction.emotion.emotion is not Emotion.NEUTRAL or instruction.emotion.intensity > 0.55:
                limits.append(
                    f"{engine.info.name} has no emotional conditioning: "
                    f"'{instruction.emotion.emotion.value}' is carried by wording only"
                )

        if caps.supports_pitch:
            params["pitch_semitones"] = instruction.pitch_semitones
        elif abs(instruction.pitch_semitones) > 0.01:
            limits.append("engine has no pitch control; pitch guidance ignored")

        dropped = [e.behavior.value for e in instruction.events]
        if dropped:
            if caps.supports_nonverbal or caps.supports_laughter:
                params["vocal_events"] = [e.to_dict() for e in instruction.events]
            else:
                limits.append(
                    "engine cannot render nonverbal events; dropped: " + ", ".join(dropped)
                )
                instruction.events = []

        if instruction.dialect and instruction.dialect not in caps.dialects:
            limits.append(
                f"dialect {instruction.dialect} not supported by {engine.info.name}; "
                f"using {profile.default_dialect or profile.accent}"
            )
            instruction.dialect = profile.default_dialect

        instruction.engine_params = params
        instruction.limitations = limits
        return instruction
