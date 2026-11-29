"""Verifiers: the checks a run must pass before it can claim success.

Every check returns evidence a human can inspect (path, line, message), never a
boolean alone. A run whose checks could not execute reports ``inconclusive``
rather than ``passed``, because "we did not look" is not "it is correct".

Standard library only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

__all__ = [
    "Check",
    "VerificationReport",
    "VERIFIERS",
    "available_verifiers",
    "run_checks",
]


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    path: str | None = None
    line: int | None = None

    def to_dict(self) -> dict:
        payload = {"name": self.name, "ok": self.ok, "detail": self.detail}
        if self.path is not None:
            payload["path"] = self.path
        if self.line is not None:
            payload["line"] = self.line
        return payload


@dataclass(frozen=True)
class VerificationReport:
    checks: tuple[Check, ...]
    ran: bool

    @property
    def passed(self) -> bool:
        return self.ran and bool(self.checks) and all(check.ok for check in self.checks)

    @property
    def status(self) -> str:
        if not self.ran or not self.checks:
            return "inconclusive"
        return "passed" if self.passed else "failed"

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "passed": self.passed,
            "ran": self.ran,
            "checks": [check.to_dict() for check in self.checks],
        }


CheckFn = Callable[[Sequence[Path], Mapping[str, object]], Iterable[Check]]


def _python_syntax(paths: Sequence[Path], context: Mapping[str, object]) -> Iterable[Check]:
    for path in paths:
        if path.suffix != ".py":
            continue
        try:
            source = path.read_text(encoding="utf-8")
            compile(source, str(path), "exec")
        except SyntaxError as exc:
            yield Check("python_syntax", False, exc.msg or "syntax error", str(path), exc.lineno)
            continue
        except (OSError, ValueError) as exc:
            yield Check("python_syntax", False, str(exc), str(path))
            continue
        yield Check("python_syntax", True, "compiles under this interpreter", str(path))


def _json_parse(paths: Sequence[Path], context: Mapping[str, object]) -> Iterable[Check]:
    for path in paths:
        if path.suffix != ".json":
            continue
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            yield Check("json_parse", False, f"{exc.msg} at line {exc.lineno}", str(path), exc.lineno)
            continue
        yield Check("json_parse", True, "valid JSON", str(path))


def _toml_parse(paths: Sequence[Path], context: Mapping[str, object]) -> Iterable[Check]:
    try:
        import tomllib
    except ModuleNotFoundError:
        yield Check("toml_parse", False, "tomllib is unavailable before Python 3.11", None)
        return
    for path in paths:
        if path.suffix != ".toml":
            continue
        try:
            tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            yield Check("toml_parse", False, str(exc), str(path))
            continue
        yield Check("toml_parse", True, "valid TOML", str(path))


def _file_exists(paths: Sequence[Path], context: Mapping[str, object]) -> Iterable[Check]:
    expected = context.get("expected_paths") or ()
    for raw in expected:
        path = Path(str(raw))
        yield Check("file_exists", path.exists(), "present" if path.exists() else "missing", str(path))


def _non_empty(paths: Sequence[Path], context: Mapping[str, object]) -> Iterable[Check]:
    for path in paths:
        if path.suffix not in {".py", ".md", ".toml", ".json", ".txt", ".yml", ".yaml"}:
            continue
        size = path.stat().st_size if path.exists() else 0
        yield Check("non_empty", size > 0, f"{size} bytes", str(path))


VERIFIERS: dict[str, CheckFn] = {
    "python_syntax": _python_syntax,
    "json_parse": _json_parse,
    "toml_parse": _toml_parse,
    "file_exists": _file_exists,
    "non_empty": _non_empty,
}

#: Default checks for a run that wrote Python sources into a workspace.
DEFAULT_VERIFIERS: tuple[str, ...] = ("file_exists", "python_syntax", "non_empty")


def available_verifiers() -> tuple[str, ...]:
    return tuple(sorted(VERIFIERS))


def run_checks(
    names: Iterable[str],
    paths: Iterable[Path],
    context: Mapping[str, object] | None = None,
) -> VerificationReport:
    """Execute every named check; unknown names make the report inconclusive."""
    wanted = [name for name in dict.fromkeys(names)]
    if not wanted:
        return VerificationReport((), False)

    known = [name for name in wanted if name in VERIFIERS]
    unknown = [name for name in wanted if name not in VERIFIERS]
    if unknown:
        checks = tuple(Check(name, False, "unknown verifier") for name in unknown)
        return VerificationReport(checks, False)

    shared = dict(context or {})
    resolved = tuple(Path(str(path)) for path in paths)
    checks: list[Check] = []
    for name in known:
        checks.extend(VERIFIERS[name](resolved, shared))
    if not checks:
        # The named checks have nothing to look at; that is not a pass.
        return VerificationReport((), False)
    return VerificationReport(tuple(checks), True)
