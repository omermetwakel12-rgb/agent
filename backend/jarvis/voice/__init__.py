from .bench import TEST_SENTENCES, benchmark_engine, run, summarize
from .engines.catalog import ENGINES, describe_all, get_engine, installed
from .instruction import (
    Pause,
    Segment,
    VocalEvent,
    VoiceInstruction,
    build_instruction,
    split_sentences,
)
from .languages import (
    ARABIC_DIALECTS,
    PROFILES,
    Dialect,
    LanguageProfile,
    detect_language,
    profile_for,
    resolve_profile,
    segment_by_language,
)
from .router import NoEngineAvailable, Selection, VoiceRouter

__all__ = [
    "TEST_SENTENCES",
    "benchmark_engine",
    "run",
    "summarize",
    "ENGINES",
    "describe_all",
    "get_engine",
    "installed",
    "Pause",
    "Segment",
    "VocalEvent",
    "VoiceInstruction",
    "build_instruction",
    "split_sentences",
    "ARABIC_DIALECTS",
    "PROFILES",
    "Dialect",
    "LanguageProfile",
    "detect_language",
    "profile_for",
    "resolve_profile",
    "segment_by_language",
    "NoEngineAvailable",
    "Selection",
    "VoiceRouter",
]
