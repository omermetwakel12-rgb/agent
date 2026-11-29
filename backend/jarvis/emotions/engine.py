"""Emotional expression engine.

Chooses an emotion, delivery style and nonverbal behaviours from conversation
context and the live operational state. The engine is the single place where
"is this the right moment to sound amused?" is decided, so the answer cannot
drift between the backend and the Android client.
"""

from __future__ import annotations

from dataclasses import dataclass

from .context import ConversationContext
from .model import EmotionState, EmotionalHistory
from .taxonomy import DeliveryStyle, Emotion, VocalBehavior

# Operational states that override conversational emotion: the system must
# never sound cheerful while it is failing or when the user must act fast.
_SERIOUS_OPERATIONAL_STATES = {"error", "recovering", "interrupted"}
_URGENT_OPERATIONAL_STATES = {"urgent"}
_FOCUSED_OPERATIONAL_STATES = {"thinking", "planning", "researching", "executing", "verifying"}


@dataclass(frozen=True)
class EmotionalDecision:
    state: EmotionState
    style: DeliveryStyle
    behaviors: tuple[VocalBehavior, ...]
    rationale: str
    allow_speech: bool = True


class EmotionalExpressionEngine:
    def __init__(self, laughter_cooldown_turns: int = 3) -> None:
        self.history = EmotionalHistory()
        self.laughter_cooldown_turns = laughter_cooldown_turns

    def decide(
        self,
        context: ConversationContext,
        *,
        operational_state: str | None = None,
        turn_index: int | None = None,
    ) -> EmotionalDecision:
        turn = context.turn_index if turn_index is None else turn_index
        op = (operational_state or "").lower()

        # 1. Operational state has veto power over levity.
        if op in _SERIOUS_OPERATIONAL_STATES:
            state = EmotionState(
                emotion=Emotion.REASSURING if op == "error" else Emotion.CONCERNED,
                intensity=0.6,
                style=DeliveryStyle.CALM_REASSURING if op == "error" else DeliveryStyle.SERIOUS_FOCUSED,
                behaviors=(VocalBehavior.BREATH_NATURAL,),
                language=context.language,
                rationale=f"operational state '{op}' forbids levity",
            )
            return self._commit(turn, state, allow_speech=True)
        if op in _URGENT_OPERATIONAL_STATES:
            state = EmotionState(
                emotion=Emotion.URGENT,
                intensity=0.8,
                style=DeliveryStyle.PROFESSIONAL,
                language=context.language,
                rationale="operational state 'urgent'",
            )
            return self._commit(turn, state, allow_speech=True)

        # 2. User distress outranks everything conversational.
        if context.is_distress or context.seriousness >= 0.8:
            behaviors = (VocalBehavior.ACK_GENTLE, VocalBehavior.BREATH_NATURAL)
            state = EmotionState(
                emotion=Emotion.EMPATHETIC,
                intensity=0.65,
                style=DeliveryStyle.CALM_REASSURING,
                behaviors=behaviors,
                language=context.language,
                rationale="user distress detected; empathy, no levity",
            )
            return self._commit(turn, state, allow_speech=True)

        # 3. Explicit dramatic/narration request.
        if context.is_dramatic_request:
            state = EmotionState(
                emotion=Emotion.THOUGHTFUL,
                intensity=0.55,
                style=DeliveryStyle.CINEMATIC,
                behaviors=(VocalBehavior.BREATH_NATURAL,),
                language=context.language,
                rationale="narration requested; cinematic register",
            )
            return self._commit(turn, state, allow_speech=True)

        # 4. Whispered request.
        if context.is_whisper_request:
            state = EmotionState(
                emotion=Emotion.CALM,
                intensity=0.4,
                style=DeliveryStyle.WHISPERED,
                behaviors=(VocalBehavior.WHISPER,),
                language=context.language,
                rationale="whisper requested",
            )
            return self._commit(turn, state, allow_speech=True)

        # 5. Humour, only when the moment is light and laughter is not on cooldown.
        if context.is_humor and context.seriousness < 0.4:
            intensity = 0.55 + (0.15 if context.is_surprise else 0.0)
            behaviors: tuple[VocalBehavior, ...] = ()
            if self.history.laughter_allowed(turn, self.laughter_cooldown_turns):
                behaviors = self._laughter_for(intensity)
            state = EmotionState(
                emotion=Emotion.PLAYFUL,
                intensity=intensity,
                style=DeliveryStyle.PLAYFUL,
                behaviors=behaviors,
                language=context.language,
                rationale="humorous turn; amused delivery" + ("" if behaviors else "; laughter on cooldown"),
            )
            return self._commit(turn, state, allow_speech=True)

        # 6. Good news.
        if context.is_good_news:
            state = EmotionState(
                emotion=Emotion.EXCITED,
                intensity=0.7,
                style=DeliveryStyle.ENERGETIC,
                behaviors=(VocalBehavior.ACK_GENTLE,),
                language=context.language,
                rationale="user shared good news; genuine enthusiasm",
            )
            return self._commit(turn, state, allow_speech=True)

        # 7. Surprise.
        if context.is_surprise:
            state = EmotionState(
                emotion=Emotion.SURPRISED,
                intensity=0.6,
                style=DeliveryStyle.CONVERSATIONAL,
                behaviors=(VocalBehavior.BREATH_SURPRISED,),
                language=context.language,
                rationale="surprise cue",
            )
            return self._commit(turn, state, allow_speech=True)

        # 8. Serious subject without distress.
        if context.seriousness >= 0.5:
            state = EmotionState(
                emotion=Emotion.SERIOUS,
                intensity=0.6,
                style=DeliveryStyle.SERIOUS_FOCUSED,
                language=context.language,
                rationale="serious subject matter",
            )
            return self._commit(turn, state, allow_speech=True)

        # 9. Technical work.
        if context.is_technical:
            state = EmotionState(
                emotion=Emotion.CONFIDENT,
                intensity=0.55,
                style=DeliveryStyle.PROFESSIONAL,
                language=context.language,
                rationale="technical discussion; focused authority",
            )
            return self._commit(turn, state, allow_speech=True)

        # 10. Default conversational warmth, varied to avoid repetition.
        emotion = self._varied_default(turn)
        state = EmotionState(
            emotion=emotion,
            intensity=0.45 if emotion is Emotion.WARM else 0.5,
            style=DeliveryStyle.WARM_FRIENDLY,
            language=context.language,
            rationale="default conversational register",
        )
        return self._commit(turn, state, allow_speech=True)

    @staticmethod
    def _laughter_for(intensity: float) -> tuple[VocalBehavior, ...]:
        if intensity < 0.5:
            return (VocalBehavior.CHUCKLE_SOFT,)
        if intensity < 0.68:
            return (VocalBehavior.CHUCKLE_SHORT,)
        if intensity < 0.8:
            return (VocalBehavior.LAUGH_WARM,)
        return (VocalBehavior.LAUGH_PLAYFUL, VocalBehavior.LAUGH_WHILE_SPEAKING)

    def _varied_default(self, turn: int) -> Emotion:
        recent = self.history.recent_emotions(2)
        if len(recent) == 2 and recent[0] is recent[1] is Emotion.WARM:
            return Emotion.FRIENDLY
        return Emotion.WARM

    def _commit(self, turn: int, state: EmotionState, *, allow_speech: bool) -> EmotionalDecision:
        # Repetition damping: the same emotion three turns running gets quieter.
        recent = self.history.recent_emotions(3)
        if len(recent) == 3 and all(e is state.emotion for e in recent):
            state = state.with_intensity(state.intensity - 0.2)
            if state.behaviors:
                state = EmotionState(
                    emotion=state.emotion,
                    intensity=state.intensity,
                    style=state.style,
                    behaviors=(),
                    language=state.language,
                    rationale=state.rationale + "; repeated emotion damped",
                )
        self.history.record(turn, state)
        return EmotionalDecision(
            state=state,
            style=state.style,
            behaviors=state.behaviors,
            rationale=state.rationale,
            allow_speech=allow_speech,
        )
