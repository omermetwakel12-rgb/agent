"""Adapters for engines that are declared but not yet installed/validated here.

Each adapter reports ``ok=False`` with an explicit reason instead of fabricating
audio. When the engine is installed and a human has listened to output, flip
``verified`` and record the result in docs/jarvis/benchmark.md.
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

from ..instruction import VoiceInstruction
from .base import AudioResult, Capabilities, CostClass, EmotionControl, EngineInfo, TTSEngine


class DeclaredEngine(TTSEngine):
    """Base for adapters whose model is optional at runtime."""

    python_module: str | None = None
    cli_name: str | None = None

    def available(self) -> tuple[bool, str]:
        if self.python_module and importlib.util.find_spec(self.python_module):
            return True, f"{self.python_module} importable"
        if self.cli_name and shutil.which(self.cli_name):
            return True, f"{self.cli_name} on PATH"
        return False, f"not installed: {self.info.install_hint}"

    def synthesize(self, instruction: VoiceInstruction, out_path: Path) -> AudioResult:
        ok, why = self.available()
        if not ok:
            return AudioResult(None, self.info.name, self.info.capabilities.sample_rate, 0.0, 0.0, ok=False, error=why)
        return AudioResult(
            None,
            self.info.name,
            self.info.capabilities.sample_rate,
            0.0,
            0.0,
            ok=False,
            error=(
                "adapter declared but not wired to this checkpoint in this build; "
                "no audio produced rather than fabricating output"
            ),
        )
