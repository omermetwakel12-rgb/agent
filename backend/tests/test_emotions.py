import pytest

from jarvis.emotions.context import ConversationContext
from jarvis.emotions.engine import EmotionalExpressionEngine
from jarvis.emotions.model import EmotionState
from jarvis.emotions.taxonomy import EMOTION_PROFILES, Emotion, VocalBehavior


def test_sixteen_emotions_are_defined():
    assert len(Emotion) == 16
    assert set(EMOTION_PROFILES) == set(Emotion)


def test_affect_scales_with_intensity_and_stays_bounded():
    low = EmotionState(emotion=Emotion.EXCITED, intensity=0.2)
    high = EmotionState(emotion=Emotion.EXCITED, intensity=0.9)
    assert abs(high.affect()["arousal"]) > abs(low.affect()["arousal"])
    for key, value in high.affect().items():
        assert -2.0 <= value <= 2.0
    assert EmotionState(emotion=Emotion.CALM, intensity=5.0).intensity == 1.0
    assert EmotionState(emotion=Emotion.CALM, intensity=-1.0).intensity == 0.0


def test_arabic_humour_produces_playful_with_laughter():
    ctx = ConversationContext.from_text("ههههه هذه نكتة مضحكة جداً", language="ar")
    decision = EmotionalExpressionEngine().decide(ctx, turn_index=0)
    assert decision.state.emotion is Emotion.PLAYFUL
    assert any(b in decision.behaviors for b in (VocalBehavior.CHUCKLE_SOFT, VocalBehavior.CHUCKLE_SHORT, VocalBehavior.LAUGH_WARM, VocalBehavior.LAUGH_PLAYFUL))


def test_distress_suppresses_laughter_even_with_humour_markers():
    ctx = ConversationContext.from_text("أنا حزين جداً اليوم هههه", language="ar")
    assert ctx.is_distress is True
    decision = EmotionalExpressionEngine().decide(ctx)
    assert decision.state.emotion is Emotion.EMPATHETIC
    assert decision.behaviors == (VocalBehavior.ACK_GENTLE, VocalBehavior.BREATH_NATURAL)


def test_error_state_vetoes_levity():
    ctx = ConversationContext.from_text("haha that was funny", language="en")
    decision = EmotionalExpressionEngine().decide(ctx, operational_state="error")
    assert decision.state.emotion is Emotion.REASSURING
    assert decision.behaviors == (VocalBehavior.BREATH_NATURAL,)


def test_laughter_cooldown_prevents_repetition():
    engine = EmotionalExpressionEngine(laughter_cooldown_turns=3)
    first = engine.decide(ConversationContext.from_text("haha funny", language="en"), turn_index=0)
    second = engine.decide(ConversationContext.from_text("haha again", language="en"), turn_index=1)
    assert first.behaviors
    assert second.behaviors == ()
    assert "cooldown" in second.rationale


def test_good_news_is_excited_not_laughing():
    decision = EmotionalExpressionEngine().decide(
        ConversationContext.from_text("I got the job! we did it", language="en")
    )
    assert decision.state.emotion is Emotion.EXCITED
    assert decision.state.intensity >= 0.6


def test_dramatic_request_selects_cinematic_style():
    decision = EmotionalExpressionEngine().decide(
        ConversationContext.from_text("tell me a story, dramatic and cinematic", language="en")
    )
    assert decision.style.value == "cinematic"


def test_serious_topic_is_serious_not_playful():
    decision = EmotionalExpressionEngine().decide(
        ConversationContext.from_text("my medical diagnosis arrived today", language="en")
    )
    assert decision.state.emotion in (Emotion.SERIOUS, Emotion.EMPATHETIC)


def test_repeated_emotion_is_damped():
    engine = EmotionalExpressionEngine()
    for turn in range(4):
        decision = engine.decide(ConversationContext.from_text("haha funny", language="en"), turn_index=turn)
    assert decision.state.intensity < 0.7
    assert "damped" in decision.rationale


def test_emotion_state_round_trips_through_dict():
    original = EmotionState(
        emotion=Emotion.PLAYFUL,
        intensity=0.66,
        behaviors=(VocalBehavior.LAUGH_WARM,),
        language="ar",
    )
    restored = EmotionState.from_dict(original.to_dict())
    assert restored.emotion is original.emotion
    assert restored.behaviors == original.behaviors
    assert restored.intensity == pytest.approx(0.66)
