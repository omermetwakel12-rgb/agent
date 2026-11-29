import pytest

from jarvis.emotions.model import EmotionState
from jarvis.emotions.taxonomy import DeliveryStyle, Emotion, VocalBehavior
from jarvis.voice.engines.base import CostClass, EmotionControl, TTSEngine
from jarvis.voice.engines.catalog import ENGINES
from jarvis.voice.engines.piper import VOICE_FOR, PiperEngine
from jarvis.voice.instruction import build_instruction, split_sentences
from jarvis.voice.languages import PROFILES, detect_language, profile_for, resolve_profile, segment_by_language
from jarvis.voice.router import NoEngineAvailable, VoiceRouter


def test_arabic_detected_from_script():
    assert detect_language("مرحباً جارفيس، هل يمكنك مساعدتي؟") == "ar"
    assert detect_language("Hey Jarvis, can you help me?") in ("en-US", "en-GB")


def test_three_first_class_profiles_exist():
    assert set(PROFILES) == {"ar", "en-GB", "en-US"}
    assert PROFILES["ar"].rtl is True
    assert PROFILES["ar"].default_dialect == "ar-MSA"


def test_only_genuinely_supported_dialects_are_flagged():
    dialects = {d.code: d for d in PROFILES["ar"].dialects}
    assert dialects["ar-MSA"].genuinely_supported
    assert dialects["ar-SA"].genuinely_supported is False


def test_code_switching_splits_arabic_and_english():
    segments = segment_by_language("اشرح لي الـ API design please")
    langs = [lang for _, lang in segments]
    assert "ar" in langs and any(l.startswith("en") for l in langs)


def test_resolve_profile_accepts_loose_inputs():
    assert resolve_profile("en", "en-GB").key == "en-GB"
    assert resolve_profile("ar", None).key == "ar"
    assert resolve_profile(None, None).key == "en-US"


def test_sentence_splitter_handles_arabic_punctuation():
    parts = split_sentences("هذا سؤال؟ وهذا جواب. وهذا ختام؛ شكراً")
    assert len(parts) >= 3


def test_instruction_carries_language_pauses_and_emotion():
    emotion = EmotionState(emotion=Emotion.SERIOUS, intensity=0.7, style=DeliveryStyle.CINEMATIC, language="ar")
    instruction = build_instruction("سأشرح الأمر. الأمر بسيط، لكنه مهم.", emotion, PROFILES["ar"])
    assert instruction.language == "ar"
    assert instruction.accent == "ar"
    assert instruction.emotion.emotion is Emotion.SERIOUS
    assert instruction.pauses and all(p.ms > 0 for p in instruction.pauses)
    assert instruction.prosody["style"] == "cinematic"
    payload = instruction.to_dict()
    assert payload["segments"][0]["language"] in ("ar", "en-US", "en-GB")


def test_piper_declares_no_emotion_control_honestly():
    caps = PiperEngine.info.capabilities
    assert caps.emotion_control is EmotionControl.NONE
    assert caps.supports_laughter is False
    assert caps.cost is CostClass.FREE_LOCAL
    assert caps.verified is True


def test_router_records_limitations_instead_of_pretending():
    # A router pinned to Piper, so the honesty of a control-free engine is what
    # is under test rather than which engine the default order happens to pick.
    router = VoiceRouter({"piper": PiperEngine()})
    emotion = EmotionState(
        emotion=Emotion.PLAYFUL,
        intensity=0.9,
        behaviors=(VocalBehavior.LAUGH_WARM,),
        language="en-GB",
    )
    instruction = router.route(
        "That was genuinely funny.", emotion, language="en-GB", require_available=False
    )
    assert instruction.engine == "piper"
    assert any("nonverbal" in lim for lim in instruction.limitations)
    assert any("no emotional conditioning" in lim for lim in instruction.limitations)
    assert instruction.events == []
    assert "length_scale" in instruction.engine_params


def test_router_prefers_expressive_engine_when_installed(monkeypatch):
    class FakeExpressive(TTSEngine):
        from jarvis.voice.engines.base import Capabilities, EngineInfo

        info = EngineInfo(
            name="fake-expressive",
            repo="test",
            summary="test engine",
            capabilities=Capabilities(
                languages=frozenset({"en", "ar"}),
                dialects=frozenset({"en-GB"}),
                emotion_control=EmotionControl.EXAGGERATION,
                supports_nonverbal=True,
                supports_speed=True,
                sample_rate=24000,
                verified=True,
            ),
        )

        def available(self):
            return True, "fake"

        def synthesize(self, instruction, out_path):
            raise NotImplementedError

    engines = {"fake-expressive": FakeExpressive(), **ENGINES}
    router = VoiceRouter(engines)
    selection = router.select("en-GB")
    assert selection.engine.info.name == "fake-expressive"
    instruction = router.route(
        "Hello there.", EmotionState(emotion=Emotion.WARM, intensity=0.6), language="en-GB"
    )
    assert instruction.engine_params["exaggeration"] > 0.4


def test_paid_engines_blocked_by_default():
    class Paid(TTSEngine):
        from jarvis.voice.engines.base import Capabilities, EngineInfo

        info = EngineInfo(
            name="paid",
            repo="test",
            summary="paid",
            capabilities=Capabilities(
                languages=frozenset({"en"}),
                cost=CostClass.PAID,
            ),
        )

        def available(self):
            return True, "cloud"

        def synthesize(self, instruction, out_path):
            raise NotImplementedError

    router = VoiceRouter({"paid": Paid()})
    with pytest.raises(NoEngineAvailable):
        router.select("en-US")


def test_piper_voice_models_cover_three_profiles():
    assert VOICE_FOR["ar"].startswith("ar_")
    assert VOICE_FOR["en-GB"].startswith("en_GB")
    assert VOICE_FOR["en-US"].startswith("en_US")
