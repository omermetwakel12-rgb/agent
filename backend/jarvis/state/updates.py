"""Spoken status updates driven by real backend events.

Rules enforced here:
* Nothing is said when the state carries no new information.
* A failure is never voiced as a success.
* Announcements are rate limited so the assistant does not narrate itself.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from ..emotions.taxonomy import Emotion
from .machine import STATES, OperationalState, SpokenPolicy, StateEvent

_LANG_ALIASES = {"ar": "ar", "ar-EG": "ar", "ar-SA": "ar", "en": "en", "en-GB": "en", "en-US": "en"}


def _lang(code: str | None) -> str:
    return _LANG_ALIASES.get(code or "en", "en")


def _n(payload: dict, key: str, default: str = "") -> str:
    value = payload.get(key, default)
    if isinstance(value, (list, tuple)):
        return "، ".join(str(v) for v in value) if value else default
    return str(value) if value not in (None, "") else default


TEMPLATES: dict[OperationalState, dict[str, str]] = {
    OperationalState.THINKING: {
        "en": "Let me think about that for a moment.",
        "ar": "دعني أفكر في الأمر لحظة.",
    },
    OperationalState.PLANNING: {
        "en": "I'll break this into a few steps and work through them: {steps}.",
        "ar": "سأقسّم هذا إلى خطوات وأعمل عليها: {steps}.",
    },
    OperationalState.RESEARCHING: {
        "en": "I'm checking {count} sources and comparing their findings.",
        "ar": "أراجع {count} مصادر وأقارن ما بينها.",
    },
    OperationalState.EXECUTING: {
        "en": "The main work is underway. I'm on {step}.",
        "ar": "التنفيذ جارٍ الآن. أعمل على {step}.",
    },
    OperationalState.VERIFYING: {
        "en": "The work is done. I'm checking the integration before I report back.",
        "ar": "انتهى التنفيذ. أتحقق الآن من التكامل قبل أن أعطيك النتيجة.",
    },
    OperationalState.WAITING_FOR_USER: {
        "en": "I need your approval before I continue: {question}",
        "ar": "أحتاج موافقتك قبل أن أكمل: {question}",
    },
    OperationalState.RECOVERING: {
        "en": "That path failed. I'm trying an alternative now.",
        "ar": "هذا المسار لم ينجح. أجرّب بديلاً الآن.",
    },
    OperationalState.ERROR: {
        "en": "I've hit a problem: {error} I'm not going to pretend that worked.",
        "ar": "واجهت مشكلة: {error} لن أدّعي أن الأمر نجح.",
    },
    OperationalState.COMPLETED: {
        "en": "Everything has been checked. {result}",
        "ar": "تم التحقق من كل شيء. {result}",
    },
}

FAILED_VERDICTS = {"failed", "error", "false", "incomplete", "partial"}


@dataclass(frozen=True)
class SpokenUpdate:
    text: str
    language: str
    state: OperationalState
    emotion: Emotion
    required: bool
    should_speak: bool
    reason: str

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "language": self.language,
            "state": self.state.value,
            "emotion": self.emotion.value,
            "required": self.required,
            "should_speak": self.should_speak,
            "reason": self.reason,
        }


class SpokenStatusPolicy:
    def __init__(
        self,
        *,
        min_gap_s: float = 12.0,
        max_per_minute: int = 4,
        dedupe_window_s: float = 30.0,
        clock=time.monotonic,
    ) -> None:
        self.min_gap_s = min_gap_s
        self.max_per_minute = max_per_minute
        self.dedupe_window_s = dedupe_window_s
        self._clock = clock
        self._last_spoken_at: float = -1e9
        self._recent: list[float] = []
        self._last_key: str | None = None
        self._last_key_at: float = -1e9

    def _rate_ok(self) -> tuple[bool, str]:
        now = self._clock()
        self._recent = [t for t in self._recent if now - t < 60.0]
        if len(self._recent) >= self.max_per_minute:
            return False, "rate limit: too many announcements this minute"
        if now - self._last_spoken_at < self.min_gap_s:
            return False, f"rate limit: {self.min_gap_s:.0f}s minimum gap"
        return True, ""

    def _mark(self) -> None:
        now = self._clock()
        self._last_spoken_at = now
        self._recent.append(now)

    def on_event(self, event: StateEvent, *, language: str = "en") -> SpokenUpdate | None:
        defn = STATES[event.state]
        if defn.spoken_policy is SpokenPolicy.SILENT:
            return None

        lang = _lang(language)
        template = TEMPLATES.get(event.state, {}).get(lang)
        if not template:
            return None

        payload = event.payload or {}
        verdict = str(payload.get("verdict", "")).lower()

        # A failed task must never be voiced with the success template.
        if event.state is OperationalState.COMPLETED and verdict in FAILED_VERDICTS:
            return SpokenUpdate(
                text=(
                    "The task did not complete successfully. "
                    + (_n(payload, "result") or _n(payload, "error") or "Nothing was finished.")
                ),
                language=lang,
                state=event.state,
                emotion=Emotion.CONCERNED,
                required=True,
                should_speak=True,
                reason="completed-with-failure verdict; using failure wording",
            )
        if event.state is OperationalState.COMPLETED and payload.get("ok") is False:
            return SpokenUpdate(
                text="The task did not complete successfully. " + (_n(payload, "error") or "The result failed verification."),
                language=lang,
                state=event.state,
                emotion=Emotion.CONCERNED,
                required=True,
                should_speak=True,
                reason="ok=false; using failure wording",
            )

        details = {
            "steps": _n(payload, "steps"),
            "count": _n(payload, "source_count", _n(payload, "count")),
            "step": _n(payload, "step", _n(payload, "tool")),
            "question": _n(payload, "question", "shall I proceed?" if lang == "en" else "هل أتابع؟"),
            "error": _n(payload, "error", "an unexpected failure" if lang == "en" else "خطأ غير متوقع"),
            "result": _n(payload, "result", _n(payload, "summary")),
        }

        # Optional states only speak when there is something concrete to say.
        if defn.spoken_policy is SpokenPolicy.OPTIONAL:
            if not any(details[k] for k in ("steps", "count", "step")):
                return None

        text = template.format(**{k: (v or "…") for k, v in details.items()}).strip()

        key = f"{event.state.value}:{text}"
        now = self._clock()
        if key == self._last_key and now - self._last_key_at < self.dedupe_window_s:
            return SpokenUpdate(text, lang, event.state, defn.tone, defn.speech_required, False, "duplicate within dedupe window")

        ok, why = self._rate_ok()
        if not ok and not (defn.speech_required and event.state in {OperationalState.ERROR}):
            return SpokenUpdate(text, lang, event.state, defn.tone, defn.speech_required, False, why)

        self._mark()
        self._last_key = key
        self._last_key_at = now
        return SpokenUpdate(text, lang, event.state, defn.tone, defn.speech_required, True, "new information")
