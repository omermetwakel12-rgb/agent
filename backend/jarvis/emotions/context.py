"""Conversation context signals used to choose an emotional response.

Signal extraction is heuristic and multilingual (Arabic + English). It is
intentionally conservative: a false positive would make the assistant sound
amused when the user is upset, which the specification forbids.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .taxonomy import Emotion


def _norm(text: str) -> str:
    """Lowercase and strip Arabic diacritics so keyword matching is stable."""
    text = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"[\u0617-\u061A\u064B-\u0652\u0670\u06D6-\u06ED]", "", text)


DISTRESS_CUES = (
    "i'm upset", "im upset", "i am upset", "i feel awful", "i feel terrible", "depressed",
    "anxious", "panic", "i lost my", "passed away", "died", "grieving", "i'm scared", "im scared",
    "emergency", "i can't take", "i cant take", "hopeless", "crying",
    "حزين", "حزينة", "زعلان", "زعلانة", "مكتئب", "قلقان", "قلقانة", "خايف", "خايفة",
    "توفى", "مات", "ماتت", "فقدت", "أحتاج مساعدة", "احتاج مساعدة", "طارئ", "أبكي", "ابكي",
    "مش قادر", "مش قادرة", "يائس", "تعبان", "تعبانة",
)

SERIOUS_TOPIC_CUES = (
    "medical", "diagnosis", "surgery", "cancer", "legal", "lawsuit", "contract", "salary",
    "resign", "divorce", "tax", "vulnerability", "breach", "death", "funeral",
    "طبي", "تشخيص", "عملية جراحية", "سرطان", "قانوني", "عقد", "راتب", "استقالة", "طلاق",
    "ضريبة", "أمن", "اختراق", "وفاة", "جنازة",
)

HUMOR_CUES = (
    "😂", "🤣", "😄", "haha", "lol", "lmao", "joke", "funny", "hilarious", "made me laugh",
    "هههه", "نكتة", "مضحك", "ضحكت", "مزحة", "أضحك", "تضحك",
)

GOOD_NEWS_CUES = (
    "good news", "great news", "we won", "i got the job", "i passed", "it worked", "we did it",
    "engaged", "promotion", "accepted", "أخبار حلوة", "أخبار سعيدة", "نجحت", "قبلوني",
    "ترقية", "خطوبة", "فرحان", "فرحانة", "مبروك",
)

SURPRISE_CUES = (
    "wow", "no way", "unbelievable", "i can't believe", "i cant believe", "surprising",
    "مفاجأة", "لا أصدق", "لا اصدق", "غير متوقع", "مذهل",
)

DRAMATIC_CUES = (
    "dramatic", "cinematic", "narrate", "tell me a story", "story", "epic", "suspense",
    "درامي", "سينمائي", "احكِ", "احكي", "قصة", "ملحمي", "تشويق",
)

TECHNICAL_CUES = (
    "code", "bug", "api", "compile", "build", "architecture", "database", "kubernetes",
    "algorithm", "refactor", "كود", "برمجة", "خطأ", "واجهة", "قاعدة بيانات", "معمارية",
)

WHISPER_CUES = ("whisper", "quietly", "سراً", "بصوت منخفض", "همس")


@dataclass(frozen=True)
class ConversationContext:
    text: str
    language: str = "en"
    turn_index: int = 0
    user_tone: str | None = None
    is_humor: bool = False
    is_good_news: bool = False
    is_distress: bool = False
    is_surprise: bool = False
    is_technical: bool = False
    is_dramatic_request: bool = False
    is_whisper_request: bool = False
    seriousness: float = 0.0
    intensity_hint: float | None = None
    prior_emotion: Emotion | None = None
    recent_emotions: tuple[Emotion, ...] = ()
    tags: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_text(
        cls,
        text: str,
        *,
        language: str = "en",
        turn_index: int = 0,
        prior_emotion: Emotion | None = None,
        recent_emotions: tuple[Emotion, ...] = (),
        extra_tags: tuple[str, ...] = (),
    ) -> "ConversationContext":
        t = _norm(text)
        has = lambda cues: any(c in t for c in cues)  # noqa: E731
        is_distress = has(DISTRESS_CUES)
        serious_topic = has(SERIOUS_TOPIC_CUES)
        seriousness = 0.0
        if is_distress:
            seriousness = 0.9
        elif serious_topic:
            seriousness = 0.6
        return cls(
            text=text,
            language=language,
            turn_index=turn_index,
            is_humor=has(HUMOR_CUES) and not is_distress,
            is_good_news=has(GOOD_NEWS_CUES) and not is_distress,
            is_distress=is_distress,
            is_surprise=has(SURPRISE_CUES),
            is_technical=has(TECHNICAL_CUES),
            is_dramatic_request=has(DRAMATIC_CUES),
            is_whisper_request=has(WHISPER_CUES),
            seriousness=seriousness,
            prior_emotion=prior_emotion,
            recent_emotions=recent_emotions,
            tags=extra_tags,
        )
