"""Long-term memory that survives restarts (SQLite on disk).

Small on purpose: the point is durability and retrieval, not embeddings.
Retrieval is lexical overlap with recency and importance weighting.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

_TOKEN = re.compile(r"[a-z0-9_\u0600-\u06FF]+", re.IGNORECASE)
_ARABIC_PREFIXES = ("وال", "بال", "كال", "فال", "لل", "ال", "و", "ب", "ل", "ك", "ف")


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN.findall(text)}


def _keys(text: str) -> set[str]:
    """Token keys that survive Arabic clitics (ال، و، ب، ل، ك، ف)."""
    keys: set[str] = set()
    for tok in _tokens(text):
        keys.add(tok)
        for prefix in _ARABIC_PREFIXES:
            if tok.startswith(prefix) and len(tok) - len(prefix) >= 3:
                keys.add(tok[len(prefix) :])
                break
    return keys


@dataclass(frozen=True)
class Memory:
    id: int
    text: str
    kind: str
    tags: tuple[str, ...]
    source: str
    importance: float
    created_at: float

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "text": self.text,
            "kind": self.kind,
            "tags": list(self.tags),
            "source": self.source,
            "importance": self.importance,
            "created_at": self.created_at,
        }


class MemoryStore:
    def __init__(self, path: str | Path = "jarvis-memory.db") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                kind TEXT NOT NULL,
                tags TEXT NOT NULL,
                source TEXT NOT NULL,
                importance REAL NOT NULL,
                created_at REAL NOT NULL
            )"""
        )
        self._conn.commit()

    def remember(
        self,
        text: str,
        *,
        kind: str = "note",
        tags: tuple[str, ...] = (),
        source: str = "user",
        importance: float = 0.5,
    ) -> Memory:
        created = time.time()
        cur = self._conn.execute(
            "INSERT INTO memories (text, kind, tags, source, importance, created_at) VALUES (?,?,?,?,?,?)",
            (text, kind, json.dumps(list(tags), ensure_ascii=False), source, float(importance), created),
        )
        self._conn.commit()
        return Memory(cur.lastrowid, text, kind, tags, source, float(importance), created)

    def recall(self, query: str, *, limit: int = 5) -> list[Memory]:
        q = _keys(query)
        rows = self._conn.execute(
            "SELECT id, text, kind, tags, source, importance, created_at FROM memories"
        ).fetchall()
        now = time.time()
        scored: list[tuple[float, Memory]] = []
        for r in rows:
            mem = Memory(r[0], r[1], r[2], tuple(json.loads(r[3] or "[]")), r[4], r[5], r[6])
            overlap = len(q & _keys(mem.text + " " + " ".join(mem.tags)))
            if q and not overlap:
                continue
            age_days = max(0.0, (now - mem.created_at) / 86400.0)
            recency = 1.0 / (1.0 + math.log1p(age_days))
            score = (overlap * 2.0) + mem.importance + 0.5 * recency
            scored.append((score, mem))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [m for _, m in scored[:limit]]

    def forget(self, memory_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM memories WHERE id=?", (memory_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def all(self, limit: int = 100) -> list[Memory]:
        rows = self._conn.execute(
            "SELECT id, text, kind, tags, source, importance, created_at FROM memories ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            Memory(r[0], r[1], r[2], tuple(json.loads(r[3] or "[]")), r[4], r[5], r[6]) for r in rows
        ]

    def count(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0])

    def close(self) -> None:
        self._conn.close()
