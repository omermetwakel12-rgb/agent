"""Nexus: one task in, one adjudicated and verified run out.

The pipeline is deliberately boring and inspectable:

1. resolve the instruction's locale and intent (rule based, no model call);
2. plan concrete steps over capabilities this process really has;
3. put every step to a dynamic council, which may block it with a reason;
4. execute the approved steps inside a jailed workspace;
5. verify the artifacts it produced, then answer in the request's language.

Nothing here invents a result. A blocked step stays blocked, a failed check
stays failed, and the answer says so. The state machine is advanced as the run
progresses so a client subscribed to ``/events`` sees the same truth.

Standard library only.
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Protocol, Sequence

from ..state.machine import OperationalState, StateMachine, StateStore, StateTransitionError
from ..tools.registry import UnifiedToolRegistry
from .council import DynamicCouncil, Proposal, assemble as assemble_council
from .graph import INV_PHI, Graph
from .verification import DEFAULT_VERIFIERS, available_verifiers, run_checks

__all__ = [
    "CAPABILITIES",
    "Limits",
    "NexusCore",
    "Plan",
    "PlannedStep",
    "RunResult",
    "Workspace",
    "detect_locale",
]

MAX_INSTRUCTION_CHARS = 2000
WRITABLE_SUFFIXES = frozenset({".py", ".md", ".txt", ".toml", ".json", ".yml", ".yaml"})

CAPABILITIES: tuple[str, ...] = (
    "memory.read",
    "memory.write",
    "graph.read",
    "tools.search",
    "fs.read",
    "fs.write",
)

_ARABIC = re.compile(r"[\u0600-\u06FF]")
_WORD = re.compile(r"[a-z0-9_]+|[\u0600-\u06FF]+", re.IGNORECASE)

_INTENTS: tuple[tuple[str, frozenset[str]], ...] = (
    (
        "scaffold",
        frozenset(
            {
                "create", "build", "scaffold", "generate", "make", "project", "app", "boilerplate",
                "أنشئ", "انشئ", "ابن", "ابنِ", "مشروع", "مشروعا", "مشروعاً", "تطبيق", "ولد",
            }
        ),
    ),
    (
        "research",
        frozenset(
            {
                "research", "compare", "best", "tools", "find", "search", "evaluate", "survey",
                "ابحث", "قارن", "أدوات", "ادوات", "أفضل", "افضل", "بحث", "قارنها",
            }
        ),
    ),
    (
        "remember",
        frozenset({"remember", "note", "احفظ", "سجل", "تذكر"}),
    ),
    (
        "recall",
        frozenset({"memory", "recall", "ذاكرة", "تذكرت", "ماذا", "تعرف"}),
    ),
    (
        "inspect",
        frozenset(
            {
                "where", "which", "function", "class", "module", "code", "call", "أين", "اين",
                "دالة", "صنف", "كود", "وحدة", "يستدعي",
            }
        ),
    ),
)


@dataclass(frozen=True)
class Limits:
    """Hard bounds applied to every run; nothing here is advisory."""

    max_steps: int = 8
    max_write_bytes: int = 120_000
    max_read_bytes: int = 200_000
    max_files_per_run: int = 12
    max_instruction_chars: int = MAX_INSTRUCTION_CHARS
    graph_depth: int = 2
    graph_limit: int = 8
    memory_limit: int = 5


class MemoryLike(Protocol):
    def recall(self, query: str, *, limit: int = 5) -> Iterable[Any]: ...

    def remember(
        self,
        text: str,
        *,
        kind: str = "episodic",
        tags: Iterable[str] = (),
        importance: float = 0.5,
        source: str = "jarvis",
    ) -> Any: ...


def detect_locale(instruction: str) -> str:
    """Arabic when the instruction is meaningfully Arabic, English otherwise."""
    letters = [ch for ch in instruction if ch.isalpha()]
    if not letters:
        return "en"
    arabic = sum(1 for ch in letters if _ARABIC.match(ch))
    return "ar" if arabic / len(letters) >= 0.3 else "en"


def _words(text: str) -> list[str]:
    return [word.lower() for word in _WORD.findall(text)]


class Workspace:
    """A jailed directory. Absolute paths and ``..`` are refused, not sanitised."""

    def __init__(self, root: str | Path, *, limits: Limits | None = None) -> None:
        self.limits = limits or Limits()
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def resolve(self, relative: str) -> Path:
        if not relative or "\x00" in relative:
            raise ValueError("empty or malformed path")
        candidate = Path(relative)
        if candidate.is_absolute():
            raise ValueError(f"absolute paths are refused: {relative}")
        if any(part == ".." for part in candidate.parts):
            raise ValueError(f"parent traversal is refused: {relative}")
        if candidate.suffix.lower() not in WRITABLE_SUFFIXES:
            raise ValueError(f"suffix not allowed: {candidate.suffix or '(none)'}")
        resolved = (self.root / candidate).resolve()
        if resolved != self.root and self.root not in resolved.parents:
            raise ValueError(f"path escapes the workspace: {relative}")
        return resolved

    def write(self, relative: str, content: str) -> Path:
        payload = content.encode("utf-8")
        if len(payload) > self.limits.max_write_bytes:
            raise ValueError(f"content exceeds {self.limits.max_write_bytes} bytes")
        path = self.resolve(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def read(self, relative: str) -> str:
        path = self.resolve(relative)
        if not path.exists():
            raise FileNotFoundError(relative)
        if path.stat().st_size > self.limits.max_read_bytes:
            raise ValueError(f"file exceeds {self.limits.max_read_bytes} bytes")
        return path.read_text(encoding="utf-8")

    def relative(self, path: Path) -> str:
        try:
            return str(path.resolve().relative_to(self.root))
        except ValueError:
            return str(path)


@dataclass
class PlannedStep:
    kind: str
    description: str
    args: dict = field(default_factory=dict)
    capabilities: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()
    verifiers: tuple[str, ...] = ()
    essential: bool = True

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "description": self.description,
            "capabilities": list(self.capabilities),
            "permissions": list(self.permissions),
            "verifiers": list(self.verifiers),
            "essential": self.essential,
        }


@dataclass
class Plan:
    intent: str
    locale: str
    steps: list[PlannedStep]
    truncated: int = 0

    def to_dict(self) -> dict:
        return {
            "intent": self.intent,
            "locale": self.locale,
            "steps": [step.to_dict() for step in self.steps],
            "truncated": self.truncated,
        }


@dataclass
class StepOutcome:
    summary: str
    data: dict = field(default_factory=dict)
    artifacts: list[str] = field(default_factory=list)


@dataclass
class RunResult:
    task_id: str
    status: str
    instruction: str
    locale: str
    intent: str
    answer: str
    plan: Plan
    steps: list[dict] = field(default_factory=list)
    councils: list[dict] = field(default_factory=list)
    verification: dict = field(default_factory=dict)
    artifacts: list[str] = field(default_factory=list)
    memory_hits: list[dict] = field(default_factory=list)
    tools: list[dict] = field(default_factory=list)
    graph: dict = field(default_factory=dict)
    state: str = OperationalState.STANDBY.value
    state_trail: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    timings: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "status": self.status,
            "instruction": self.instruction,
            "locale": self.locale,
            "intent": self.intent,
            "answer": self.answer,
            "plan": self.plan.to_dict(),
            "steps": self.steps,
            "councils": self.councils,
            "verification": self.verification,
            "artifacts": self.artifacts,
            "memory_hits": self.memory_hits,
            "tools": self.tools,
            "graph": self.graph,
            "state": self.state,
            "state_trail": self.state_trail,
            "warnings": self.warnings,
            "limitations": self.limitations,
            "timings": self.timings,
        }


class NexusCore:
    """Runs one instruction through plan, council, execution and verification."""

    def __init__(
        self,
        *,
        memory: MemoryLike | None = None,
        workspace: str | Path = "workspace",
        graph: Graph | None = None,
        tools: UnifiedToolRegistry | None = None,
        limits: Limits | None = None,
        council: DynamicCouncil | None = None,
        index_root: str | Path | None = None,
        allow_paid: bool = False,
        granted_permissions: Iterable[str] = ("fs.read", "fs.write"),
        state_store: StateStore | None = None,
    ) -> None:
        self.limits = limits or Limits()
        self.workspace = Workspace(workspace, limits=self.limits)
        self.memory = memory
        self.graph = graph or Graph()
        self.tools = tools or UnifiedToolRegistry()
        self.index_root = Path(index_root).resolve() if index_root else None
        self.allow_paid = allow_paid
        self.council = council or assemble_council(
            capabilities=self._capabilities(),
            verifiers=available_verifiers(),
            allow_paid=allow_paid,
            granted_permissions=granted_permissions,
        )
        self.state = StateMachine(state_store or StateStore(":memory:"))
        self._handlers: dict[str, Callable[[PlannedStep, Mapping[str, object]], StepOutcome]] = {
            "memory.recall": self._do_memory_recall,
            "memory.remember": self._do_memory_remember,
            "graph.query": self._do_graph_query,
            "graph.index": self._do_graph_index,
            "tools.search": self._do_tools_search,
            "workspace.write": self._do_workspace_write,
            "workspace.read": self._do_workspace_read,
        }

    # -- description ------------------------------------------------------
    def _capabilities(self) -> tuple[str, ...]:
        caps = ["graph.read", "tools.search", "fs.read", "fs.write"]
        if self.memory is not None:
            caps.extend(["memory.read", "memory.write"])
        return tuple(caps)

    def capabilities(self) -> tuple[str, ...]:
        return self._capabilities()

    def describe(self) -> dict:
        return {
            "capabilities": list(self._capabilities()),
            "step_kinds": sorted(self._handlers),
            "verifiers": list(available_verifiers()),
            "council_members": [member.name for member in self.council.members],
            "limits": {
                "max_steps": self.limits.max_steps,
                "max_write_bytes": self.limits.max_write_bytes,
                "max_files_per_run": self.limits.max_files_per_run,
                "max_instruction_chars": self.limits.max_instruction_chars,
            },
            "workspace": str(self.workspace.root),
            "planner": "deterministic",
            "allow_paid": self.allow_paid,
        }

    # -- planning ---------------------------------------------------------
    def plan(self, instruction: str, *, locale: str | None = None, max_steps: int | None = None) -> Plan:
        text = instruction.strip()
        if not text:
            raise ValueError("instruction must not be empty")
        if len(text) > self.limits.max_instruction_chars:
            raise ValueError(f"instruction exceeds {self.limits.max_instruction_chars} characters")

        resolved_locale = locale or detect_locale(text)
        if resolved_locale not in {"ar", "en"}:
            raise ValueError(f"unsupported locale '{resolved_locale}'")

        intent = self._classify(text)
        steps = self._steps_for(intent, text)
        budget = self.limits.max_steps if max_steps is None else max(1, min(int(max_steps), self.limits.max_steps))
        truncated = max(0, len(steps) - budget)
        return Plan(intent=intent, locale=resolved_locale, steps=steps[:budget], truncated=truncated)

    def _classify(self, text: str) -> str:
        words = set(_words(text))
        for intent, keywords in _INTENTS:
            if words & keywords:
                return intent
        return "answer"

    def _steps_for(self, intent: str, text: str) -> list[PlannedStep]:
        if intent == "scaffold":
            return self._scaffold_steps(text)
        if intent == "research":
            return [
                self._step("memory.recall", "Recall what is already known about this request", query=text),
                self._step("tools.search", "Search the unified tool registry for candidates", query=text),
            ]
        if intent == "inspect":
            steps = [self._step("memory.recall", "Recall prior context", query=text)]
            if not len(self.graph):
                steps.append(self._step("graph.index", "Index the configured source tree"))
            steps.append(self._step("graph.query", "Rank the code graph around the request", query=text))
            return steps
        if intent == "remember":
            return [
                self._step(
                    "memory.remember",
                    "Store the fact in durable memory",
                    text=self._strip_trigger(text),
                    kind="fact",
                    importance=0.7,
                ),
                self._step("memory.recall", "Confirm it is retrievable", query=self._strip_trigger(text)),
            ]
        if intent == "recall":
            return [self._step("memory.recall", "Recall matching memories", query=text)]
        return [
            self._step("memory.recall", "Recall prior context", query=text),
            self._step("tools.search", "Check whether a registered tool applies", query=text),
        ]

    def _scaffold_steps(self, text: str) -> list[PlannedStep]:
        slug = self._slug(text)
        files = self._scaffold_files(slug, text)
        steps = [self._step("memory.recall", "Recall prior context", query=text)]
        for relative, content in files.items():
            steps.append(
                self._step(
                    "workspace.write",
                    f"Write {relative}",
                    path=relative,
                    content=content,
                    verifiers=list(DEFAULT_VERIFIERS),
                )
            )
        steps.append(
            self._step(
                "memory.remember",
                "Record what was built",
                text=f"Scaffolded project '{slug}' with {len(files)} files from instruction: {text}",
                kind="episodic",
                importance=0.6,
                essential=False,
            )
        )
        return steps

    def _step(self, step_kind: str, description: str, **args: object) -> PlannedStep:
        meta = {
            "memory.recall": (("memory.read",), ()),
            "memory.remember": (("memory.write",), ()),
            "graph.query": (("graph.read",), ()),
            "graph.index": (("graph.read", "fs.read"), ("fs.read",)),
            "tools.search": (("tools.search",), ()),
            "workspace.write": (("fs.write",), ("fs.write",)),
            "workspace.read": (("fs.read",), ("fs.read",)),
        }[step_kind]
        capabilities, permissions = meta
        verifiers = tuple(str(v) for v in args.pop("verifiers", ()))
        essential = bool(args.pop("essential", True))
        return PlannedStep(
            kind=step_kind,
            description=description,
            args=dict(args),
            capabilities=capabilities,
            permissions=permissions,
            verifiers=verifiers,
            essential=essential,
        )

    @staticmethod
    def _strip_trigger(text: str) -> str:
        cleaned = re.sub(
            r"^\s*(please\s+)?(remember(\s+that)?|note\s+that|احفظ|سجل|تذكر)\s*[:：]?\s*",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        return cleaned or text.strip()

    @staticmethod
    def _slug(text: str) -> str:
        ascii_words = re.findall(r"[a-zA-Z0-9]+", text)
        if ascii_words:
            slug = "-".join(word.lower() for word in ascii_words[:3])
        else:
            slug = "jarvis-project"
        return slug[:40].strip("-") or "jarvis-project"

    @staticmethod
    def _scaffold_files(slug: str, instruction: str) -> dict[str, str]:
        title = slug.replace("-", " ").title()
        readme = f"""# {title}

Scaffolded by JARVIS Nexus from the instruction:

> {instruction.strip()[:300]}

## Run

```bash
python3 app.py        # serves http://127.0.0.1:8000
python3 -m unittest discover -s tests -v
```

Standard library only: no dependency to install.
"""
        app = '''"""Minimal HTTP service generated by JARVIS Nexus."""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    server_version = "NexusScaffold/1.0"

    def do_GET(self) -> None:  # noqa: N802 - the stdlib names it this way
        if self.path in {"/", "/healthz"}:
            body = {"ok": True, "service": "scaffold"}
            self._respond(200, body)
        else:
            self._respond(404, {"error": "not found"})

    def _respond(self, status: int, payload: dict) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, fmt: str, *args: object) -> None:
        return


def make_server(port: int = 8000) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"listening on http://127.0.0.1:{port}")
    make_server(port).serve_forever()
'''
        tests = '''import threading
import unittest
import urllib.request

import app


class ScaffoldTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = app.make_server(0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_healthz(self) -> None:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/healthz", timeout=5) as response:
            self.assertEqual(response.status, 200)

    def test_not_found(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(f"http://127.0.0.1:{self.port}/missing", timeout=5)
        self.assertEqual(caught.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
'''
        pyproject = f'''[project]
name = "{slug}"
version = "0.1.0"
description = "Scaffolded by JARVIS Nexus"
requires-python = ">=3.10"
dependencies = []
'''
        return {
            "README.md": readme,
            "app.py": app,
            "pyproject.toml": pyproject,
            "tests/test_app.py": tests,
        }

    # -- execution --------------------------------------------------------
    def run(
        self,
        instruction: str,
        *,
        locale: str | None = None,
        max_steps: int | None = None,
        approve_dangerous: bool = False,
        task_id: str | None = None,
    ) -> RunResult:
        started = time.perf_counter()
        result = RunResult(
            task_id=task_id or uuid.uuid4().hex,
            status="in_progress",
            instruction=instruction.strip(),
            locale="en",
            intent="answer",
            answer="",
            plan=Plan(intent="answer", locale="en", steps=[]),
        )
        trail: list[str] = []

        def go(state: OperationalState) -> None:
            if self.state.state is state:
                return
            try:
                self.state.transition(state, reason="nexus run")
            except StateTransitionError as exc:
                result.warnings.append(f"state {state.value} unreachable: {exc}")
                return
            trail.append(state.value)

        try:
            go(OperationalState.THINKING)
            plan_started = time.perf_counter()
            plan = self.plan(instruction, locale=locale, max_steps=max_steps)
            result.plan = plan
            result.locale = plan.locale
            result.intent = plan.intent
            plan_ms = (time.perf_counter() - plan_started) * 1000
            go(OperationalState.PLANNING)
            if plan.truncated:
                result.warnings.append(f"plan truncated by {plan.truncated} steps to respect the budget")

            if plan.intent == "research":
                go(OperationalState.RESEARCHING)

            exec_started = time.perf_counter()
            writes_used = 0
            artifacts: list[str] = []
            verifier_names: list[str] = []
            for index, step in enumerate(plan.steps):
                proposal = Proposal(
                    step_id=f"s{index + 1}",
                    kind=step.kind,
                    description=step.description,
                    capabilities=step.capabilities,
                    permissions=step.permissions,
                    args=step.args,
                )
                verdict = self.council.convene(
                    proposal,
                    {
                        "approve_dangerous": approve_dangerous,
                        "write_budget": self.limits.max_files_per_run,
                        "writes_used": writes_used,
                        "verifiers": step.verifiers,
                    },
                )
                result.councils.append(verdict.to_dict())
                if not verdict.approved:
                    result.steps.append(
                        {
                            "step_id": proposal.step_id,
                            "kind": step.kind,
                            "status": "blocked",
                            "summary": "; ".join(verdict.blockers) or "council did not approve",
                            "ms": 0,
                        }
                    )
                    if step.essential:
                        result.status = "blocked"
                    continue

                go(OperationalState.EXECUTING)
                step_started = time.perf_counter()
                try:
                    outcome = self._handlers[step.kind](step, {"locale": plan.locale, "writes_used": writes_used})
                except Exception as exc:  # noqa: BLE001 - every failure belongs in the report
                    result.steps.append(
                        {
                            "step_id": proposal.step_id,
                            "kind": step.kind,
                            "status": "failed",
                            "summary": f"{type(exc).__name__}: {exc}",
                            "ms": round((time.perf_counter() - step_started) * 1000, 2),
                        }
                    )
                    if step.essential:
                        result.status = "failed"
                    continue

                if step.kind == "workspace.write":
                    writes_used += 1
                if outcome.artifacts:
                    artifacts.extend(outcome.artifacts)
                    verifier_names.extend(step.verifiers)
                result.steps.append(
                    {
                        "step_id": proposal.step_id,
                        "kind": step.kind,
                        "status": "ok",
                        "summary": outcome.summary,
                        "data": outcome.data,
                        "ms": round((time.perf_counter() - step_started) * 1000, 2),
                    }
                )
                if step.kind == "memory.recall":
                    result.memory_hits = outcome.data.get("hits", [])
                elif step.kind == "tools.search":
                    result.tools = outcome.data.get("tools", [])
                elif step.kind == "graph.query":
                    result.graph = outcome.data
            exec_ms = (time.perf_counter() - exec_started) * 1000

            verify_started = time.perf_counter()
            go(OperationalState.VERIFYING)
            report = self._verify(artifacts, verifier_names)
            result.verification = report.to_dict()
            verify_ms = (time.perf_counter() - verify_started) * 1000
            result.artifacts = sorted(set(artifacts))

            blocked = [step for step in result.steps if step["status"] == "blocked"]
            failed = [step for step in result.steps if step["status"] == "failed"]
            if failed or report.status == "failed":
                result.status = "failed"
                go(OperationalState.ERROR)
            elif blocked:
                result.status = "blocked"
                go(OperationalState.ERROR)
            elif not result.steps:
                result.status = "failed"
                result.warnings.append("the plan produced no steps")
                go(OperationalState.ERROR)
            else:
                result.status = "completed"
                go(OperationalState.COMPLETED)

            result.answer = self._compose_answer(result, plan)
            result.timings = {
                "plan_ms": round(plan_ms, 2),
                "execute_ms": round(exec_ms, 2),
                "verify_ms": round(verify_ms, 2),
                "total_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        except Exception as exc:  # noqa: BLE001 - the run must always return a report
            result.status = "failed"
            result.answer = self._failure_answer(result, exc)
            result.warnings.append(f"{type(exc).__name__}: {exc}")
            go(OperationalState.ERROR)
            result.timings["total_ms"] = round((time.perf_counter() - started) * 1000, 2)

        self._persist(result)
        result.state = self.state.state.value
        result.state_trail = trail
        result.limitations = self._limitations(result)
        return result

    def _persist(self, result: RunResult) -> None:
        """Flush durable stores; a failing disk is reported, never hidden."""
        for name in ("memory",):
            store = getattr(self, name, None)
            flush = getattr(store, "flush", None)
            if not callable(flush):
                continue
            try:
                flush()
            except OSError as exc:
                result.warnings.append(f"{name} could not be persisted: {exc}")

    # -- verification -----------------------------------------------------
    def _verify(self, artifacts: Sequence[str], verifiers: Sequence[str]) -> Any:
        if not artifacts:
            return run_checks((), ())
        names = sorted(set(verifiers) or set(DEFAULT_VERIFIERS))
        paths = [self.workspace.root / artifact for artifact in artifacts]
        context: dict[str, object] = {"expected_paths": [str(path) for path in paths]}
        return run_checks(names, paths, context)

    def _compose_answer(self, result: RunResult, plan: Plan) -> str:
        verification = result.verification.get("status", "inconclusive")
        artifacts = result.artifacts
        arabic = plan.locale == "ar"

        if arabic:
            if result.status == "completed" and result.intent == "remember":
                head = "حفظت المعلومة في الذاكرة الدائمة، وأستطيع استرجاعها لاحقاً."
            elif result.status == "completed" and result.intent == "recall":
                head = (
                    f"استعدت {len(result.memory_hits)} عنصراً مطابقاً من الذاكرة."
                    if result.memory_hits
                    else "لم أجد شيئاً مطابقاً في الذاكرة."
                )
            elif result.status == "completed" and verification == "passed":
                head = "أنجزت المهمة وتحققت من كل ملف كتبته."
            elif result.status == "completed":
                head = "أنجزت المهمة، ولم أكتب ملفات لأتحقق منها."
            elif result.status == "blocked":
                head = "أوقف مجلس المراجعة خطوة أساسية، لذلك لم أنفذ التغيير."
            elif result.status == "partial":
                head = "نفذت بعض الخطوات وفشل بعضها."
            else:
                head = "توقفت المهمة لأن خطوة أساسية فشلت."
            parts = [head]
            if artifacts:
                listed = "، ".join(f"`{name}`" for name in artifacts[:6])
                parts.append(f"الملفات المكتوبة: {listed}.")
            if result.memory_hits and result.intent not in {"recall", "remember"}:
                parts.append(f"استعدت {len(result.memory_hits)} عنصراً من الذاكرة.")
            if result.tools:
                tops = "، ".join(f"{tool['name']} ({tool['cost']})" for tool in result.tools[:3])
                parts.append(f"أدوات مرشحة من السجل: {tops}.")
            elif result.intent == "research":
                parts.append("لم أجد أداة مطابقة في السجل المحلي.")
            origin = (result.graph or {}).get("resolved") or (result.graph or {}).get("origin")
            if origin:
                found = len((result.graph or {}).get("results", []))
                parts.append(f"أقرب عقدة في مخطط الكود: `{origin}` مع {found} عقدة مرتبطة.")
            parts.append(f"حالة التحقق: {verification}.")
            if result.warnings:
                parts.append("ملاحظات: " + "؛ ".join(result.warnings[:3]) + ".")
            return " ".join(parts)

        if result.status == "completed" and result.intent == "remember":
            head = "Saved to durable memory; it is retrievable on the next request."
        elif result.status == "completed" and result.intent == "recall":
            head = (
                f"Recalled {len(result.memory_hits)} matching memory item(s)."
                if result.memory_hits
                else "Nothing in memory matched that request."
            )
        elif result.status == "completed" and verification == "passed":
            head = "Done, and every file I wrote was checked."
        elif result.status == "completed":
            head = "Done. Nothing was written, so there was no artifact to check."
        elif result.status == "blocked":
            head = "A council blocked an essential step, so the change was not made."
        elif result.status == "partial":
            head = "Some steps ran and some failed."
        else:
            head = "The run stopped because an essential step failed."
        parts = [head]
        if artifacts:
            parts.append("Files written: " + ", ".join(f"`{name}`" for name in artifacts[:6]) + ".")
        if result.memory_hits and result.intent not in {"recall", "remember"}:
            parts.append(f"Recalled {len(result.memory_hits)} memory item(s).")
        if result.tools:
            tops = ", ".join(f"{tool['name']} ({tool['cost']})" for tool in result.tools[:3])
            parts.append(f"Registry candidates: {tops}.")
        elif result.intent == "research":
            parts.append("No matching entry in the local registry.")
        origin = (result.graph or {}).get("resolved") or (result.graph or {}).get("origin")
        if origin:
            found = len((result.graph or {}).get("results", []))
            parts.append(f"Nearest code node: `{origin}` with {found} related node(s).")
        parts.append(f"Verification: {verification}.")
        if result.warnings:
            parts.append("Notes: " + "; ".join(result.warnings[:3]) + ".")
        return " ".join(parts)

    def _failure_answer(self, result: RunResult, exc: Exception) -> str:
        if result.locale == "ar":
            return f"تعذر إكمال التشغيل: {type(exc).__name__}."
        return f"The run could not be completed: {type(exc).__name__}."

    def _limitations(self, result: RunResult) -> list[str]:
        notes = [
            "The planner is deterministic; no language model rewrites the plan.",
        ]
        if result.intent == "research":
            notes.append(
                "Tool search returns catalogue metadata from the local registry, not live web results."
            )
            if not result.tools:
                notes.append(
                    "The registry describes tools in English, so an Arabic query can legitimately match nothing."
                )
        if result.intent == "scaffold":
            notes.append("The scaffold is a fixed stdlib template, not generated prose.")
        if result.verification.get("status") == "inconclusive":
            notes.append("Nothing was written, so no artifact check was applicable.")
        return notes

    # -- handlers ---------------------------------------------------------
    def _do_memory_recall(self, step: PlannedStep, context: Mapping[str, object]) -> StepOutcome:
        if self.memory is None:
            raise RuntimeError("no memory store is attached")
        query = str(step.args.get("query", ""))
        records = list(self.memory.recall(query, limit=self.limits.memory_limit))
        hits = [
            {
                "text": getattr(record, "text", str(record))[:400],
                "kind": getattr(record, "kind", "unknown"),
                "importance": getattr(record, "importance", None),
            }
            for record in records
        ]
        return StepOutcome(f"{len(hits)} memory item(s) matched", {"hits": hits, "query": query})

    def _do_memory_remember(self, step: PlannedStep, context: Mapping[str, object]) -> StepOutcome:
        if self.memory is None:
            raise RuntimeError("no memory store is attached")
        text = str(step.args.get("text", "")).strip()
        record = self.memory.remember(
            text,
            kind=str(step.args.get("kind", "episodic")),
            importance=float(step.args.get("importance", 0.5)),
            source="nexus",
        )
        return StepOutcome("memory recorded", {"kind": getattr(record, "kind", "episodic")})

    def _do_graph_query(self, step: PlannedStep, context: Mapping[str, object]) -> StepOutcome:
        query = str(step.args.get("query", ""))
        origin = self._resolve_origin(query)
        if origin is None:
            return StepOutcome("no graph node matched the request", {"origin": None, "results": [], "matched_by": "label"})

        results = self._graph_rank(origin)
        used = origin
        if not results:
            module = self._module_of(origin)
            if module and module != origin:
                results = self._graph_rank(module)
                used = module
        if not results:
            callers = self.graph.dependents(origin)
            if callers:
                results = [
                    {"node": node, "score": round(self.graph.node(node).weight * INV_PHI, 6)}
                    for node in callers[: self.limits.graph_limit]
                ]
                used = origin
        note = f"{len(results)} related node(s) around {used}"
        if used != origin:
            note = f"{len(results)} related node(s) around {used} (nearest module of {origin})"
        return StepOutcome(note, {"origin": origin, "resolved": used, "results": results})

    def _graph_rank(self, origin: str) -> list[dict]:
        ranked = self.graph.relevance(
            origin, max_depth=self.limits.graph_depth, limit=self.limits.graph_limit
        )
        return [{"node": node, "score": round(score, 6)} for node, score in ranked]

    def _module_of(self, node_id: str) -> str | None:
        node = self.graph.node(node_id)
        path = str(node.meta.get("path", ""))
        if not path:
            return None
        for candidate in self.graph.nodes():
            if candidate.kind == "module" and str(candidate.meta.get("path", "")) == path:
                return candidate.id
        return None

    def _do_graph_index(self, step: PlannedStep, context: Mapping[str, object]) -> StepOutcome:
        root = self.index_root or self.workspace.root
        report = self.graph.index_codebase(str(root), include_tests=False, max_files=400)
        return StepOutcome(
            f"indexed {report.get('files_scanned', 0)} file(s)",
            {"root": str(root), "files": report.get("files_scanned", 0), "nodes": report.get("nodes", 0)},
        )

    def _do_tools_search(self, step: PlannedStep, context: Mapping[str, object]) -> StepOutcome:
        query = str(step.args.get("query", ""))
        found = self.tools.search(query, limit=5)
        return StepOutcome(f"{len(found)} candidate tool(s)", {"tools": found, "query": query})

    def _do_workspace_write(self, step: PlannedStep, context: Mapping[str, object]) -> StepOutcome:
        path = self.workspace.write(str(step.args["path"]), str(step.args["content"]))
        relative = self.workspace.relative(path)
        return StepOutcome(f"wrote {relative} ({path.stat().st_size} bytes)", {"path": relative}, [relative])

    def _do_workspace_read(self, step: PlannedStep, context: Mapping[str, object]) -> StepOutcome:
        relative = str(step.args["path"])
        text = self.workspace.read(relative)
        return StepOutcome(f"read {relative} ({len(text)} chars)", {"path": relative, "preview": text[:400]})

    def _resolve_origin(self, query: str) -> str | None:
        words = set(_words(query))
        if not words:
            return None
        best: tuple[float, str] | None = None
        for node in self.graph.nodes():
            label_words = set(_words(f"{node.label} {node.id}"))
            overlap = len(words & label_words)
            if overlap and (best is None or overlap > best[0]):
                best = (float(overlap), node.id)
        return best[1] if best else None
