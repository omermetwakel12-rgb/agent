"""Operational state machine.

The state is real: it is driven by backend events, persisted to SQLite, and
replayed to a reconnecting client. The orb, the spoken updates and the emotion
policy all read from this single source of truth.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

from ..emotions.taxonomy import Emotion


class OperationalState(str, Enum):
    STANDBY = "standby"
    WAKE_DETECTED = "wake_detected"
    LISTENING = "listening"
    UNDERSTANDING = "understanding"
    THINKING = "thinking"
    PLANNING = "planning"
    RESEARCHING = "researching"
    EXECUTING = "executing"
    VERIFYING = "verifying"
    WAITING_FOR_USER = "waiting_for_user"
    SPEAKING = "speaking"
    INTERRUPTED = "interrupted"
    RECOVERING = "recovering"
    ERROR = "error"
    COMPLETED = "completed"


class SpokenPolicy(str, Enum):
    SILENT = "silent"
    OPTIONAL = "optional"
    REQUIRED = "required"


@dataclass(frozen=True)
class OrbProfile:
    """Visual contract shared with the Android orb."""

    hue: str
    pulse_hz: float
    energy: float
    jitter: float
    motion: str

    def to_dict(self) -> dict:
        return {
            "hue": self.hue,
            "pulse_hz": self.pulse_hz,
            "energy": self.energy,
            "jitter": self.jitter,
            "motion": self.motion,
        }


@dataclass(frozen=True)
class StateDefinition:
    state: OperationalState
    description: str
    entry_conditions: tuple[str, ...]
    exit_conditions: tuple[str, ...]
    event: str
    orb: OrbProfile
    spoken_policy: SpokenPolicy
    tone: Emotion
    speech_required: bool
    interruptible: bool
    allows_levity: bool = True

    def to_dict(self) -> dict:
        return {
            "state": self.state.value,
            "description": self.description,
            "entry_conditions": list(self.entry_conditions),
            "exit_conditions": list(self.exit_conditions),
            "event": self.event,
            "orb": self.orb.to_dict(),
            "spoken_policy": self.spoken_policy.value,
            "tone": self.tone.value,
            "speech_required": self.speech_required,
            "interruptible": self.interruptible,
            "allows_levity": self.allows_levity,
        }


S = OperationalState

STATES: dict[OperationalState, StateDefinition] = {
    S.STANDBY: StateDefinition(
        S.STANDBY, "Idle, wake word armed.", ("turn finished", "app resumed", "recovery complete"),
        ("wake word detected", "user opens chat"), "state.standby",
        OrbProfile("deep_blue", 0.25, 0.18, 0.05, "drift"), SpokenPolicy.SILENT, Emotion.CALM, False, True,
    ),
    S.WAKE_DETECTED: StateDefinition(
        S.WAKE_DETECTED, "Wake phrase heard, microphone opening.", ("wake phrase matched",),
        ("audio capture started", "timeout"), "state.wake", OrbProfile("cyan", 1.6, 0.55, 0.2, "bloom"),
        SpokenPolicy.SILENT, Emotion.WARM, False, True,
    ),
    S.LISTENING: StateDefinition(
        S.LISTENING, "Capturing the user's speech.", ("capture started",),
        ("speech ended", "user interrupted", "silence timeout"), "state.listening",
        OrbProfile("sky", 0.9, 0.45, 0.12, "ripple"), SpokenPolicy.SILENT, Emotion.CALM, False, True,
    ),
    S.UNDERSTANDING: StateDefinition(
        S.UNDERSTANDING, "Transcribing and interpreting the request.", ("speech ended", "text submitted"),
        ("intent resolved", "clarification needed"), "state.understanding",
        OrbProfile("teal", 1.2, 0.5, 0.15, "swirl"), SpokenPolicy.SILENT, Emotion.THOUGHTFUL, False, True,
    ),
    S.THINKING: StateDefinition(
        S.THINKING, "Reasoning about the request.", ("intent resolved",),
        ("plan ready", "answer ready", "error"), "state.thinking",
        OrbProfile("blue", 0.6, 0.5, 0.1, "orbit"), SpokenPolicy.OPTIONAL, Emotion.THOUGHTFUL, False, True,
    ),
    S.PLANNING: StateDefinition(
        S.PLANNING, "Breaking the goal into steps.", ("complex request recognised",),
        ("plan accepted", "error"), "state.planning",
        OrbProfile("indigo", 0.7, 0.55, 0.12, "weave"), SpokenPolicy.OPTIONAL, Emotion.CONFIDENT, False, True,
    ),
    S.RESEARCHING: StateDefinition(
        S.RESEARCHING, "Gathering and comparing sources.", ("research tool invoked",),
        ("sources gathered", "error"), "state.researching",
        OrbProfile("azure", 0.8, 0.6, 0.18, "scan"), SpokenPolicy.OPTIONAL, Emotion.CONFIDENT, False, True,
    ),
    S.EXECUTING: StateDefinition(
        S.EXECUTING, "Running tools and writing output.", ("tool call started",),
        ("tool call finished", "error", "approval needed"), "state.executing",
        OrbProfile("electric_blue", 1.1, 0.7, 0.22, "pulse"), SpokenPolicy.OPTIONAL, Emotion.CONFIDENT, False, True,
    ),
    S.VERIFYING: StateDefinition(
        S.VERIFYING, "Checking that the result is correct.", ("tool call finished",),
        ("verification passed", "verification failed"), "state.verifying",
        OrbProfile("steel", 0.9, 0.55, 0.1, "sweep"), SpokenPolicy.OPTIONAL, Emotion.SERIOUS, False, True,
    ),
    S.WAITING_FOR_USER: StateDefinition(
        S.WAITING_FOR_USER, "Blocked on user approval or input.", ("approval required", "clarification required"),
        ("approval granted", "approval denied", "input received"), "state.waiting",
        OrbProfile("amber", 0.5, 0.45, 0.08, "breathe"), SpokenPolicy.REQUIRED, Emotion.SERIOUS, True, True,
    ),
    S.SPEAKING: StateDefinition(
        S.SPEAKING, "Playing the spoken response.", ("response audio ready",),
        ("playback finished", "user interrupted"), "state.speaking",
        OrbProfile("bright_blue", 0.0, 0.0, 0.0, "audio_reactive"), SpokenPolicy.SILENT, Emotion.WARM, False, True,
    ),
    S.INTERRUPTED: StateDefinition(
        S.INTERRUPTED, "User interrupted speech or execution.", ("barge-in detected",),
        ("listening resumed", "cancelled"), "state.interrupted",
        OrbProfile("pale_blue", 0.4, 0.35, 0.3, "shrink"), SpokenPolicy.SILENT, Emotion.CONCERNED, False, True,
        allows_levity=False,
    ),
    S.RECOVERING: StateDefinition(
        S.RECOVERING, "Recovering from a failure with a fallback.", ("error handled",),
        ("recovered", "error escalated"), "state.recovering",
        OrbProfile("violet", 0.6, 0.4, 0.25, "gather"), SpokenPolicy.OPTIONAL, Emotion.REASSURING, False, False,
        allows_levity=False,
    ),
    S.ERROR: StateDefinition(
        S.ERROR, "A step failed and needs attention.", ("unhandled failure", "verification failed"),
        ("recovery started", "user acknowledged"), "state.error",
        OrbProfile("red", 0.35, 0.3, 0.4, "flicker"), SpokenPolicy.REQUIRED, Emotion.CONCERNED, True, False,
        allows_levity=False,
    ),
    S.COMPLETED: StateDefinition(
        S.COMPLETED, "Task finished and verified.", ("verification passed", "answer delivered"),
        ("standby", "new request"), "state.completed",
        OrbProfile("aqua", 0.45, 0.4, 0.06, "settle"), SpokenPolicy.REQUIRED, Emotion.SATISFIED, True, True,
    ),
}

TRANSITIONS: dict[OperationalState, frozenset[OperationalState]] = {
    S.STANDBY: frozenset({S.WAKE_DETECTED, S.LISTENING, S.THINKING}),
    S.WAKE_DETECTED: frozenset({S.LISTENING, S.STANDBY, S.ERROR}),
    S.LISTENING: frozenset({S.UNDERSTANDING, S.INTERRUPTED, S.STANDBY, S.ERROR}),
    S.UNDERSTANDING: frozenset({S.THINKING, S.WAITING_FOR_USER, S.ERROR, S.COMPLETED}),
    S.THINKING: frozenset({S.PLANNING, S.RESEARCHING, S.EXECUTING, S.SPEAKING, S.WAITING_FOR_USER, S.ERROR, S.COMPLETED}),
    S.PLANNING: frozenset({S.RESEARCHING, S.EXECUTING, S.WAITING_FOR_USER, S.ERROR, S.SPEAKING}),
    S.RESEARCHING: frozenset({S.EXECUTING, S.VERIFYING, S.THINKING, S.ERROR, S.WAITING_FOR_USER, S.SPEAKING}),
    S.EXECUTING: frozenset({S.VERIFYING, S.RESEARCHING, S.WAITING_FOR_USER, S.ERROR, S.INTERRUPTED, S.COMPLETED, S.SPEAKING}),
    S.VERIFYING: frozenset({S.COMPLETED, S.ERROR, S.RECOVERING, S.EXECUTING, S.SPEAKING}),
    S.WAITING_FOR_USER: frozenset({S.EXECUTING, S.PLANNING, S.RESEARCHING, S.THINKING, S.STANDBY, S.ERROR, S.SPEAKING}),
    S.SPEAKING: frozenset({S.STANDBY, S.LISTENING, S.INTERRUPTED, S.COMPLETED, S.THINKING}),
    S.INTERRUPTED: frozenset({S.LISTENING, S.STANDBY, S.THINKING, S.ERROR}),
    S.RECOVERING: frozenset({S.EXECUTING, S.RESEARCHING, S.VERIFYING, S.ERROR, S.WAITING_FOR_USER}),
    S.ERROR: frozenset({S.RECOVERING, S.STANDBY, S.LISTENING, S.THINKING}),
    S.COMPLETED: frozenset({S.STANDBY, S.LISTENING, S.THINKING, S.SPEAKING}),
}


class StateTransitionError(RuntimeError):
    pass


@dataclass(frozen=True)
class StateEvent:
    id: int
    ts: float
    state: OperationalState
    previous: OperationalState | None
    event: str
    reason: str
    payload: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ts": self.ts,
            "state": self.state.value,
            "previous": self.previous.value if self.previous else None,
            "event": self.event,
            "reason": self.reason,
            "payload": self.payload,
            "definition": STATES[self.state].to_dict(),
        }


class StateStore:
    """Durable event log plus current-state snapshot."""

    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, state TEXT, previous TEXT, event TEXT, reason TEXT, payload TEXT)"
        )
        self._conn.execute("CREATE TABLE IF NOT EXISTS snapshot (k TEXT PRIMARY KEY, v TEXT)")
        self._conn.commit()

    def append(self, state: OperationalState, previous: OperationalState | None, event: str, reason: str, payload: dict) -> StateEvent:
        ts = time.time()
        cur = self._conn.execute(
            "INSERT INTO events (ts, state, previous, event, reason, payload) VALUES (?,?,?,?,?,?)",
            (ts, state.value, previous.value if previous else None, event, reason, json.dumps(payload, ensure_ascii=False)),
        )
        self._conn.execute(
            "INSERT INTO snapshot (k, v) VALUES ('current', ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
            (state.value,),
        )
        self._conn.commit()
        return StateEvent(cur.lastrowid, ts, state, previous, event, reason, payload)

    def since(self, event_id: int = 0, limit: int = 200) -> list[StateEvent]:
        rows = self._conn.execute(
            "SELECT id, ts, state, previous, event, reason, payload FROM events WHERE id > ? ORDER BY id LIMIT ?",
            (event_id, limit),
        ).fetchall()
        return [
            StateEvent(r[0], r[1], OperationalState(r[2]), OperationalState(r[3]) if r[3] else None, r[4], r[5], json.loads(r[6] or "{}"))
            for r in rows
        ]

    def current(self) -> OperationalState | None:
        row = self._conn.execute("SELECT v FROM snapshot WHERE k='current'").fetchone()
        return OperationalState(row[0]) if row else None

    def close(self) -> None:
        self._conn.close()


class StateMachine:
    """Validated transitions with persistence and subscriber fan-out."""

    def __init__(self, store: StateStore | None = None, *, strict: bool = True) -> None:
        self.store = store or StateStore()
        self.strict = strict
        self._lock = threading.RLock()
        restored = self.store.current()
        self._state = restored or OperationalState.STANDBY
        self._subscribers: list[Callable[[StateEvent], None]] = []

    @property
    def state(self) -> OperationalState:
        return self._state

    def definition(self) -> StateDefinition:
        return STATES[self._state]

    def subscribe(self, fn: Callable[[StateEvent], None]) -> None:
        self._subscribers.append(fn)

    def allowed(self, target: OperationalState) -> bool:
        return target in TRANSITIONS[self._state] or target is self._state

    def transition(
        self,
        target: OperationalState,
        *,
        reason: str = "",
        payload: dict | None = None,
        event: str | None = None,
    ) -> StateEvent:
        with self._lock:
            if target is not self._state and not self.allowed(target):
                if self.strict:
                    raise StateTransitionError(
                        f"{self._state.value} -> {target.value} is not an allowed transition"
                    )
            previous = self._state
            self._state = target
            ev = self.store.append(
                target,
                previous,
                event or STATES[target].event,
                reason,
                payload or {},
            )
            for fn in list(self._subscribers):
                fn(ev)
            return ev

    def replay(self, last_event_id: int = 0, limit: int = 200) -> list[StateEvent]:
        """Everything a reconnecting client missed."""
        return self.store.since(last_event_id, limit=limit)

    def orb(self) -> dict:
        d = self.definition()
        return {**d.orb.to_dict(), "state": self._state.value, "tone": d.tone.value}
