"""CLI-Anything / CLI-Hub adapter.

CLI-Hub is the registry of AI-controllable command-line tools; CLI-Anything
generates new CLIs. Both are driven through the sandboxed executor, so an
agent-generated command never gets an unrestricted shell.

The upstream CLI surface is configurable (``JARVIS_CLI_HUB_CMD``). When the
binary is absent, every method reports that clearly and nothing runs.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .executor import CommandPolicy, ExecResult, SandboxedExecutor
from .registry import RegistrationResult, UnifiedToolRegistry
from .schema import CostInfo, CostTier, ToolDescriptor, Trust

SAFE_BINARY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
ALLOWED_LICENSES = ("MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause", "ISC", "MPL-2.0", "GPL-3.0", "LGPL-3.0")


@dataclass
class CliHubAdapter:
    executor: SandboxedExecutor
    command: list[str] | None = None
    timeout_s: float = 90.0
    approved_licenses: tuple[str, ...] = ALLOWED_LICENSES
    _installed: dict[str, dict] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.command is None:
            raw = os.environ.get("JARVIS_CLI_HUB_CMD", "").strip()
            self.command = shlex.split(raw) if raw else ["cli-hub"]
        self.executor.register(
            CommandPolicy(
                name="cli-hub",
                binary=self.command[0],
                timeout_s=self.timeout_s,
                max_output_bytes=262144,
                requires_approval=True,
                memory_limit_mb=2048,
            )
        )

    # ------------------------------------------------------------ availability
    def available(self) -> tuple[bool, str]:
        if not self.command or not shutil.which(self.command[0]):
            return False, (
                "CLI-Hub is not installed. Install it and set JARVIS_CLI_HUB_CMD "
                "(default: 'cli-hub')."
            )
        return True, "cli-hub on PATH"

    def _run(self, args: list[str], *, stdin: str | None = None) -> ExecResult:
        if not self.command:
            return ExecResult(False, error="CLI-Hub command is not configured")
        return self.executor.run("cli-hub", [*self.command[1:], *args], stdin=stdin)

    def _json(self, args: list[str]) -> tuple[bool, object]:
        result = self._run([*args, "--json"])
        if not result.ok:
            return False, result.error or result.stderr
        text = result.stdout.strip()
        if not text:
            return False, "empty response from CLI-Hub"
        try:
            return True, json.loads(text)
        except json.JSONDecodeError:
            for line in reversed(text.splitlines()):
                try:
                    return True, json.loads(line)
                except json.JSONDecodeError:
                    continue
            return False, "CLI-Hub did not return JSON"

    # -------------------------------------------------------------- discovery
    def search(self, query: str, limit: int = 10) -> tuple[bool, object]:
        return self._json(["search", query, "--limit", str(limit)])

    def inspect(self, name: str) -> tuple[bool, object]:
        return self._json(["inspect", name])

    def list_installed(self) -> tuple[bool, object]:
        return self._json(["list", "--installed"])

    # ----------------------------------------------------------------- mutate
    def install(self, name: str, *, license_check: bool = True) -> tuple[bool, object]:
        if not SAFE_BINARY.match(name):
            return False, "invalid tool name"
        if license_check:
            ok, meta = self.inspect(name)
            if ok and isinstance(meta, dict):
                lic = str(meta.get("license", "")).strip()
                if lic and not any(lic.startswith(a) for a in self.approved_licenses):
                    return False, f"license '{lic}' is not on the approved list"
        result = self._run(["install", name, "--yes"])
        if not result.ok:
            return False, result.error or result.stderr
        return True, {"installed": name, "stdout": result.stdout[-2000:]}

    def update(self, name: str) -> tuple[bool, object]:
        result = self._run(["update", name, "--yes"])
        return result.ok, (result.stdout[-2000:] if result.ok else result.error or result.stderr)

    def remove(self, name: str) -> tuple[bool, object]:
        result = self._run(["remove", name, "--yes"])
        return result.ok, (result.stdout[-2000:] if result.ok else result.error or result.stderr)

    def validate(self, name: str) -> tuple[bool, object]:
        return self._json(["validate", name])

    # --------------------------------------------------------------- registry
    def register_into(self, registry: UnifiedToolRegistry, query: str, *, limit: int = 10) -> list[RegistrationResult]:
        ok, payload = self.search(query, limit=limit)
        if not ok or not isinstance(payload, (list, dict)):
            return []
        items = payload.get("tools", payload) if isinstance(payload, dict) else payload
        results: list[RegistrationResult] = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("id")
            if not name or not SAFE_BINARY.match(str(name)):
                continue
            descriptor = ToolDescriptor(
                provider="cli-anything",
                name=str(name),
                description=str(item.get("description") or f"CLI tool {name}"),
                input_schema=item.get("input_schema") or {"type": "object", "properties": {"args": {"type": "array"}}},
                output_schema=item.get("output_schema") or {"type": "object"},
                auth="none",
                permissions=("process.exec",),
                cost=CostInfo(CostTier.FREE, note="local process; install size is the real cost"),
                trust=Trust.DECLARED,
                source="cli-anything",
                last_validated=item.get("validated_at"),
                tags=tuple(item.get("tags") or ("cli", "cli-hub")),
            )
            results.append(registry.register(descriptor))
            self._installed[str(name)] = item
        return results

    def execute(self, name: str, args: list[str], *, cwd: str | None = None) -> ExecResult:
        if not SAFE_BINARY.match(name):
            return ExecResult(False, error="invalid tool name")
        if name not in self._installed:
            return ExecResult(False, error=f"'{name}' is not a registered CLI-Hub tool")
        self.executor.register(
            CommandPolicy(
                name=f"cli:{name}",
                binary=name,
                timeout_s=120.0,
                max_output_bytes=131072,
                requires_approval=True,
            )
        )
        return self.executor.run(f"cli:{name}", args, cwd=cwd)


@dataclass
class CliAnythingGenerator:
    """Generates a new CLI for a piece of software via CLI-Anything."""

    executor: SandboxedExecutor
    command: list[str] | None = None

    def __post_init__(self) -> None:
        if self.command is None:
            raw = os.environ.get("JARVIS_CLI_ANYTHING_CMD", "").strip()
            self.command = shlex.split(raw) if raw else ["cli-anything"]
        self.executor.register(
            CommandPolicy(
                name="cli-anything",
                binary=self.command[0],
                allowed_subcommands=frozenset({"generate"}),
                timeout_s=300.0,
                requires_approval=True,
            )
        )

    def available(self) -> tuple[bool, str]:
        if not self.command or not shutil.which(self.command[0]):
            return False, "CLI-Anything is not installed (set JARVIS_CLI_ANYTHING_CMD)"
        return True, "cli-anything on PATH"

    def generate(self, software: str, output_dir: str = "generated") -> ExecResult:
        return self.executor.run(
            "cli-anything", [*self.command[1:], "generate", software, "--out", output_dir]
        )
