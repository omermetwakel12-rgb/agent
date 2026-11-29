"""Benchmark harness: measures what actually happened, never what was promised.

Run with real engines installed. Engines that cannot synthesise are recorded as
skipped with the reason, so a report can never imply an untested engine won.
"""

from __future__ import annotations

import json
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..emotions.model import EmotionState
from ..emotions.taxonomy import Emotion
from .engines.base import AudioResult, TTSEngine
from .engines.catalog import ENGINES
from .instruction import build_instruction
from .languages import PROFILES

TEST_SENTENCES: dict[str, list[str]] = {
    "ar": [
        "مرحباً، أنا جارفيس. سأساعدك في البحث عن أفضل أدوات الذكاء الاصطناعي المفتوحة المصدر.",
        "وجدت ثلاثة خيارات واعدة، لكن واحداً منها فقط يعمل على جهازك دون اتصال بالإنترنت.",
        "هل تريد أن أبدأ بإنشاء المشروع الآن، أم أن نراجع الخطة أولاً؟",
    ],
    "en-GB": [
        "Good evening. I've checked the sources and I'm ready to walk you through what I found.",
        "There's one caveat, and I'd rather mention it before we commit to anything.",
        "Shall I go ahead and build the first draft, or would you prefer to review the plan?",
    ],
    "en-US": [
        "Hey, I found three strong candidates and one of them runs entirely offline.",
        "I'd like your approval before I change anything in the repository.",
        "Here's what I completed, and here's what still needs your input.",
    ],
}


@dataclass
class SampleResult:
    engine: str
    language: str
    sentence_index: int
    ok: bool
    latency_s: float = 0.0
    duration_s: float = 0.0
    rtf: float = 0.0
    sample_rate: int = 0
    error: str = ""
    limitations: list[str] = field(default_factory=list)
    applied: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "engine": self.engine,
            "language": self.language,
            "sentence_index": self.sentence_index,
            "ok": self.ok,
            "latency_s": round(self.latency_s, 3),
            "duration_s": round(self.duration_s, 3),
            "rtf": round(self.rtf, 3),
            "sample_rate": self.sample_rate,
            "error": self.error,
            "limitations": self.limitations,
            "applied": self.applied,
        }


def benchmark_engine(
    engine: TTSEngine,
    out_dir: Path,
    *,
    languages: tuple[str, ...] = ("ar", "en-GB", "en-US"),
    emotion: EmotionState | None = None,
) -> list[SampleResult]:
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[SampleResult] = []
    emotion = emotion or EmotionState(emotion=Emotion.WARM, intensity=0.5)
    for lang in languages:
        profile = PROFILES[lang]
        if not engine.supports_language(profile.key):
            results.append(SampleResult(engine.info.name, lang, -1, ok=False, error="language not supported"))
            continue
        for i, sentence in enumerate(TEST_SENTENCES[lang]):
            instruction = build_instruction(sentence, emotion, profile)
            out = out_dir / f"{engine.info.name}-{lang}-{i}.wav"
            res: AudioResult = engine.synthesize(instruction, out)
            rtf = (res.latency_s / res.duration_s) if res.duration_s else 0.0
            results.append(
                SampleResult(
                    engine=res.engine,
                    language=lang,
                    sentence_index=i,
                    ok=res.ok,
                    latency_s=res.latency_s,
                    duration_s=res.duration_s,
                    rtf=rtf,
                    sample_rate=res.sample_rate,
                    error=res.error,
                    limitations=res.limitations,
                    applied=res.applied,
                )
            )
    return results


def summarize(results: list[SampleResult]) -> dict:
    by_engine: dict[str, dict] = {}
    for r in results:
        agg = by_engine.setdefault(
            r.engine,
            {"samples": 0, "ok": 0, "latencies": [], "rtfs": [], "limitations": set(), "languages": set()},
        )
        agg["samples"] += 1
        agg["languages"].add(r.language)
        if r.ok:
            agg["ok"] += 1
            agg["latencies"].append(r.latency_s)
            agg["rtfs"].append(r.rtf)
        agg["limitations"].update(r.limitations)
    out = {}
    for name, agg in by_engine.items():
        out[name] = {
            "samples": agg["samples"],
            "ok": agg["ok"],
            "languages": sorted(agg["languages"]),
            "median_latency_s": round(statistics.median(agg["latencies"]), 3) if agg["latencies"] else None,
            "median_rtf": round(statistics.median(agg["rtfs"]), 3) if agg["rtfs"] else None,
            "limitations": sorted(agg["limitations"]),
        }
    return out


def run(
    out_dir: Path,
    engines: dict[str, TTSEngine] | None = None,
    *,
    languages: tuple[str, ...] = ("ar", "en-GB", "en-US"),
) -> dict:
    engines = engines or ENGINES
    started = time.time()
    all_results: list[SampleResult] = []
    skipped: dict[str, str] = {}
    for name, engine in engines.items():
        ok, why = engine.available()
        if not ok:
            skipped[name] = why
            continue
        all_results.extend(benchmark_engine(engine, out_dir, languages=languages))
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
        "languages": list(languages),
        "results": [r.to_dict() for r in all_results],
        "summary": summarize(all_results),
        "skipped": skipped,
        "notes": [
            "Latency and RTF are measured. Naturalness, emotion and pronunciation require human listening.",
            "An engine absent from 'summary' was not installed; it was not evaluated.",
        ],
    }
    (out_dir / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "report.md").write_text(to_markdown(report), encoding="utf-8")
    return report


def to_markdown(report: dict) -> str:
    lines = ["# Voice benchmark", "", f"Generated: {report['generated_at']}", ""]
    lines.append("| Engine | Samples | OK | Languages | Median latency (s) | Median RTF |")
    lines.append("|---|---|---|---|---|---|")
    for name, s in report["summary"].items():
        lines.append(
            f"| {name} | {s['samples']} | {s['ok']} | {', '.join(s['languages'])} | "
            f"{s['median_latency_s']} | {s['median_rtf']} |"
        )
    if report["skipped"]:
        lines += ["", "## Not evaluated (not installed)", ""]
        for name, why in report["skipped"].items():
            lines.append(f"- **{name}**: {why}")
    if report["summary"]:
        lines += ["", "## Limitations reported by the engines themselves", ""]
        for name, s in report["summary"].items():
            if s["limitations"]:
                lines.append(f"### {name}")
                for lim in s["limitations"]:
                    lines.append(f"- {lim}")
    lines += ["", "## Not measured here", "", "Naturalness, emotional authenticity, pronunciation and dialect consistency require human listeners; this harness does not score them."]
    return "\n".join(lines) + "\n"
