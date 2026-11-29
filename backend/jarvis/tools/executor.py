"""Controlled process executor for CLI tools.

Every CLI runs through here: allowlisted binary, validated subcommand, jailed
working directory, scrubbed environment, resource limits, timeout, output cap
and an append-only audit log. There is no ``shell=True`` anywhere.
"""

from __future__ import annotations

import json
import os
import re
import resource
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

_SECRET_ENV = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|AUTH)", re.IGNORECASE)
_SAFE_ENV = ("PATH", "LANG", "LC_ALL", "TZ", "HOME")


@dataclass(frozen=True)
class CommandPolicy:
    name: str
    binary: str
    allowed_subcommands: frozenset[str] = frozenset()
    arg_pattern: str | None = None
    timeout_s: float = 30.0
    max_output_bytes: int = 65536
    restrict_paths: bool = True
    requires_approval: bool = False
    env_allow: tuple[str, ...] = ()
    memory_limit_mb: int = 1024
    file_size_limit_mb: int = 16


@dataclass
class ExecResult:
    ok: bool
    code: int = -1
    stdout: str = ""
    stderr: str = ""
    duration_s: float = 0.0
    truncated: bool = False
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "code": self.code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "duration_s": round(self.duration_s, 3),
            "truncated": self.truncated,
            "error": self.error,
        }


class PolicyViolation(RuntimeError):
    pass


def _preexec(policy: CommandPolicy):
    def apply() -> None:
        cpu = max(1, int(policy.timeout_s) + 1)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
        mem = policy.memory_limit_mb * 1024 * 1024
        try:
            resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        except (ValueError, OSError):
            pass
        fsize = policy.file_size_limit_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
        resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))
        os.setsid()

    return apply


class SandboxedExecutor:
    def __init__(
        self,
        root: str | Path,
        policies: dict[str, CommandPolicy],
        *,
        audit_path: str | Path | None = None,
        approver: Callable[[CommandPolicy, list[str]], bool] | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.policies = dict(policies)
        self.approver = approver
        self.audit_path = Path(audit_path) if audit_path else None
        if self.audit_path:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)

    def register(self, policy: CommandPolicy) -> None:
        self.policies[policy.name] = policy

    def _audit(self, record: dict) -> None:
        if not self.audit_path:
            return
        with self.audit_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _validate(self, policy: CommandPolicy, args: list[str], cwd: Path) -> None:
        if policy.allowed_subcommands:
            if not args or args[0] not in policy.allowed_subcommands:
                raise PolicyViolation(f"subcommand not allowed: {args[:1] or ['<none>']}")
        if policy.arg_pattern and not re.fullmatch(policy.arg_pattern, " ".join(args)):
            raise PolicyViolation("arguments did not match the allowed pattern")
        if any("\x00" in a or len(a) > 4096 for a in args):
            raise PolicyViolation("argument rejected")
        if policy.restrict_paths:
            for arg in args:
                if arg.startswith(("/", "~", "./", "../")) or "/" in arg:
                    target = (cwd / arg).resolve() if not arg.startswith("/") else Path(arg).resolve()
                    if not str(target).startswith(str(self.root)):
                        raise PolicyViolation(f"path escapes the workspace: {arg}")

    def _env(self, policy: CommandPolicy, extra: dict[str, str] | None) -> dict[str, str]:
        env = {k: os.environ[k] for k in _SAFE_ENV if k in os.environ}
        env["PATH"] = os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")
        for key in policy.env_allow:
            if extra and key in extra:
                env[key] = extra[key]
        return env

    def run(
        self,
        policy_name: str,
        args: list[str],
        *,
        cwd: str | None = None,
        stdin: str | None = None,
        env: dict[str, str] | None = None,
    ) -> ExecResult:
        started = time.perf_counter()
        policy = self.policies.get(policy_name)
        if not policy:
            return ExecResult(False, error=f"no policy named '{policy_name}'")

        workdir = (self.root / cwd).resolve() if cwd else self.root
        if not str(workdir).startswith(str(self.root)):
            return ExecResult(False, error="working directory escapes the workspace")

        binary = shutil.which(policy.binary)
        if not binary:
            return ExecResult(False, error=f"binary '{policy.binary}' not installed")

        try:
            self._validate(policy, args, workdir)
        except PolicyViolation as exc:
            self._audit({"ts": time.time(), "policy": policy_name, "argv": redact_argv(args), "blocked": str(exc)})
            return ExecResult(False, error=str(exc))

        if policy.requires_approval:
            if not self.approver or not self.approver(policy, args):
                return ExecResult(False, error="approval required and not granted")

        workdir.mkdir(parents=True, exist_ok=True)
        cmd = [binary, *args]
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(workdir),
                env=self._env(policy, env),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                preexec_fn=_preexec(policy),
            )
        except OSError as exc:
            return ExecResult(False, error=f"failed to start: {exc}")

        truncated = False
        try:
            out, err = proc.communicate(input=stdin, timeout=policy.timeout_s)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            self._audit({"ts": time.time(), "policy": policy_name, "argv": redact_argv(args), "timeout": policy.timeout_s})
            return ExecResult(False, error=f"timed out after {policy.timeout_s}s", duration_s=time.perf_counter() - started)

        out, err = out or "", err or ""
        if len(out) > policy.max_output_bytes:
            out, truncated = out[: policy.max_output_bytes], True
        if len(err) > policy.max_output_bytes:
            err, truncated = err[: policy.max_output_bytes], True

        duration = time.perf_counter() - started
        result = ExecResult(proc.returncode == 0, proc.returncode, out, err, duration, truncated)
        self._audit(
            {
                "ts": time.time(),
                "policy": policy_name,
                "argv": redact_argv(args),
                "code": proc.returncode,
                "duration_s": round(duration, 3),
                "truncated": truncated,
                "ok": result.ok,
            }
        )
        return result



SECRET_FLAG = re.compile(r"^--?(?:[\w-]*(?:token|key|password|passwd|secret|credential|auth)[\w-]*)$", re.I)
INLINE_SECRET = re.compile(r"(?P<prefix>--?[\w-]*(?:token|key|password|passwd|secret)=\S+)", re.I)
TOKEN_SHAPES = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{12,}\b"),
)
REDACTED = "<redacted>"


def redact(text: str) -> str:
    """Mask anything that looks like a credential before it reaches a log."""
    out = text
    for pattern in TOKEN_SHAPES:
        out = pattern.sub(REDACTED, out)
    out = INLINE_SECRET.sub(lambda m: m.group("prefix").split("=")[0] + "=" + REDACTED, out)
    return out


def redact_argv(args: list[str]) -> list[str]:
    """Mask the value after a secret-looking flag, and any credential-shaped token."""
    out: list[str] = []
    hide_next = False
    for arg in args:
        if hide_next:
            out.append(REDACTED)
            hide_next = False
            continue
        if SECRET_FLAG.match(arg):
            out.append(arg)
            hide_next = True
            continue
        out.append(redact(arg))
    return out


def secret_env_keys(env: dict[str, str] | None = None) -> list[str]:
    env = env if env is not None else os.environ
    return sorted(k for k in env if _SECRET_ENV.search(k))
