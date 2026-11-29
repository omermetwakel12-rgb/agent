"""Language, accent and dialect profiles, plus detection and code-switching.

Arabic is a first-class profile, not a fallback. Each dialect is tagged with
whether a model genuinely supports it, so the UI can only offer what exists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Dialect:
    code: str
    label: str
    # Engines known to support this dialect with a real checkpoint.
    supported_by: tuple[str, ...] = ()

    @property
    def genuinely_supported(self) -> bool:
        return bool(self.supported_by)


ARABIC_DIALECTS: tuple[Dialect, ...] = (
    Dialect("ar-MSA", "Modern Standard Arabic", ("chatterbox-multilingual", "voxcpm", "piper")),
    Dialect("ar-EG", "Egyptian Arabic", ("chatterbox-multilingual",)),
    Dialect("ar-SA", "Gulf / Saudi Arabic", ()),
    Dialect("ar-MA", "Moroccan Arabic", ()),
    Dialect("ar-LB", "Levantine Arabic", ()),
)


@dataclass(frozen=True)
class LanguageProfile:
    """A first-class voice profile."""

    key: str
    language: str
    accent: str
    display_name: str
    bcp47: str
    rtl: bool = False
    dialects: tuple[Dialect, ...] = ()
    default_dialect: str | None = None
    # Relative pause lengths in ms used by the segmenter.
    sentence_pause_ms: int = 320
    clause_pause_ms: int = 140
    ellipsis_pause_ms: int = 480
    prosody_notes: str = ""

    def dialect(self, code: str | None) -> Dialect | None:
        if not code:
            return None
        return next((d for d in self.dialects if d.code == code), None)


PROFILES: dict[str, LanguageProfile] = {
    "ar": LanguageProfile(
        key="ar",
        language="ar",
        accent="ar",
        display_name="العربية (فصحى)",
        bcp47="ar",
        rtl=True,
        dialects=ARABIC_DIALECTS,
        default_dialect="ar-MSA",
        sentence_pause_ms=340,
        clause_pause_ms=150,
        ellipsis_pause_ms=520,
        prosody_notes=(
            "Arabic carries meaning on consonant length and vowel quality; avoid exaggerated "
            "pitch swings that flatten emphasis. Keep final-syllable lengthening before pauses."
        ),
    ),
    "en-GB": LanguageProfile(
        key="en-GB",
        language="en",
        accent="en-GB",
        display_name="British English",
        bcp47="en-GB",
        sentence_pause_ms=300,
        clause_pause_ms=130,
        ellipsis_pause_ms=460,
        prosody_notes=(
            "British delivery: narrower pitch range, crisper consonants, falling terminal "
            "contours on statements, understated emphasis."
        ),
    ),
    "en-US": LanguageProfile(
        key="en-US",
        language="en",
        accent="en-US",
        display_name="American English",
        bcp47="en-US",
        sentence_pause_ms=280,
        clause_pause_ms=120,
        ellipsis_pause_ms=440,
        prosody_notes=(
            "American delivery: wider pitch range, flatter vowels, stronger stress on content "
            "words, rising terminals on friendly questions."
        ),
    ),
}

DEFAULT_PROFILE = "en-US"

_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def arabic_ratio(text: str) -> float:
    letters = [c for c in text if c.isalpha() or _ARABIC_RE.match(c)]
    if not letters:
        return 0.0
    arabic = sum(1 for c in letters if _ARABIC_RE.match(c))
    return arabic / len(letters)


def detect_language(text: str, fallback: str = DEFAULT_PROFILE) -> str:
    """Detect the dominant profile key. Arabic wins when script is Arabic.

    Accent cannot be inferred from text, so an English detection returns the
    configured fallback accent rather than guessing.
    """
    if arabic_ratio(text) >= 0.25:
        return "ar"
    if _LATIN_RE.search(text):
        return fallback if fallback.startswith("en") else "en-US"
    return fallback


def segment_by_language(text: str, fallback: str = "en-US") -> list[tuple[str, str]]:
    """Split a mixed Arabic/English utterance into per-language segments.

    Code-switching inside a sentence is preserved at token boundaries so the
    router can synthesise each span with the engine that handles it best.
    """
    tokens = re.split(r"(\s+)", text)
    out: list[tuple[str, str]] = []
    for tok in tokens:
        if not tok:
            continue
        if tok.isspace():
            if out:
                out[-1] = (out[-1][0] + tok, out[-1][1])
            continue
        lang = detect_language(tok, fallback)
        if out and out[-1][1] == lang:
            out[-1] = (out[-1][0] + tok, lang)
        else:
            out.append((tok, lang))
    return [(t, l) for t, l in out if t.strip()]


def profile_for(key: str) -> LanguageProfile:
    return PROFILES.get(key) or PROFILES[DEFAULT_PROFILE]


def resolve_profile(language: str | None, accent: str | None) -> LanguageProfile:
    """Pick a profile from loose inputs like ('en', 'en-GB') or ('ar', None)."""
    for candidate in (accent, language):
        if candidate in PROFILES:
            return PROFILES[candidate]
    if language == "ar" or (accent or "").startswith("ar"):
        return PROFILES["ar"]
    if language == "en":
        return PROFILES[DEFAULT_PROFILE]
    return PROFILES[DEFAULT_PROFILE]
