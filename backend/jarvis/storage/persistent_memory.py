"""Durable memory that survives restarts and syncs across devices.

Two stores, one truth:

* a local JSON file (atomic replace) that always works, even offline
* the Supabase tables from ``supabase/migrations/001_jarvis_core_schema.sql``

Text is compressed before it is written (zlib + base64) to keep rows small on a
free tier; the preview column keeps listings readable without inflating the
payload. Recall ranks with lexical overlap, importance and golden-ratio decay
over age, matching the graph engine's scoring so code, tools and memories share
one notion of "close".

Nothing here raises when Supabase is unreachable. :meth:`sync` returns a report
that says what happened, because a phone in a tunnel still has to remember.
"""

from __future__ import annotations

import base64
import binascii
import datetime
import gzip
import hashlib
import json
import math
import os
import re
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from ..core.graph import PHI, Graph, decay
from .supabase_client import SupabaseClient, SupabaseError, SupabaseUnavailable

MEMORY_TABLE = "jarvis_memory"
NODE_TABLE = "jarvis_graph_nodes"
EDGE_TABLE = "jarvis_graph_edges"

FORMAT = 1
TOKEN = re.compile(r"[a-z0-9_\u0600-\u06FF]+", re.IGNORECASE)
ARABIC_PREFIXES = ("وال", "بال", "كال", "فال", "لل", "ال", "و", "ب", "ل", "ك", "ف")

# A memory keeps 1/phi of its weight after this many hours, so a week-old note
# still ranks above a month-old one at equal importance.
DEFAULT_TAU_HOURS = 168.0


def _tokens(text: str) -> set[str]:
    keys: set[str] = set()
    for token in TOKEN.findall(text.lower()):
        keys.add(token)
        for prefix in ARABIC_PREFIXES:
            if token.startswith(prefix) and len(token) - len(prefix) >= 3:
                keys.add(token[len(prefix) :])
                break
    return keys


def compress_text(text: str) -> str:
    raw = text.encode("utf-8")
    return base64.b64encode(zlib.compress(raw, 9)).decode("ascii")


def decompress_text(payload: str) -> str:
    return zlib.decompress(base64.b64decode(payload)).decode("utf-8")


def checksum(text: str, kind: str) -> str:
    return hashlib.sha256(f"{kind}\x00{text}".encode("utf-8")).hexdigest()


@dataclass(slots=True)
class MemoryRecord:
    checksum: str
    kind: str
    text: str
    tags: tuple[str, ...] = ()
    importance: float = 0.5
    source: str = "jarvis"
    created_at: float = field(default_factory=time.time)
    last_used_at: float = field(default_factory=time.time)
    hits: int = 0
    namespace: str = "default"
    embedding: list[float] | None = None

    @property
    def preview(self) -> str:
        line = " ".join(self.text.split())
        return line[:160]

    def age_hours(self, now: float | None = None) -> float:
        return max(0.0, ((now if now is not None else time.time()) - self.created_at) / 3600.0)

    def phi_weight(self, now: float | None = None, tau_hours: float = DEFAULT_TAU_HOURS) -> float:
        """Importance after golden-ratio decay over age (one phi step per tau)."""
        steps = self.age_hours(now) / tau_hours
        return float(self.importance) * (1.0 / PHI) ** steps

    def to_row(self, namespace: str | None = None) -> dict:
        row: dict[str, Any] = {
            "namespace": namespace or self.namespace,
            "kind": self.kind,
            "checksum": self.checksum,
            "content": compress_text(self.text),
            "content_encoding": "zlib+base64",
            "preview": self.preview,
            "tags": list(self.tags),
            "importance": float(self.importance),
            "phi_weight": round(self.phi_weight(), 6),
            "hits": int(self.hits),
            "source": self.source,
            "created_at": _iso(self.created_at),
            "last_used_at": _iso(self.last_used_at),
        }
        if self.embedding:
            row["embedding"] = [float(x) for x in self.embedding]
        return row

    @classmethod
    def from_row(cls, row: dict) -> "MemoryRecord":
        content = row.get("content") or ""
        encoding = row.get("content_encoding") or "zlib+base64"
        try:
            if encoding == "zlib+base64":
                text = decompress_text(content)
            elif encoding == "gzip+base64":
                text = gzip.decompress(base64.b64decode(content)).decode("utf-8")
            else:
                text = str(content)
        except (zlib.error, OSError, ValueError, binascii.Error):
            text = row.get("preview") or ""
        return cls(
            checksum=row.get("checksum") or checksum(text, row.get("kind", "note")),
            kind=row.get("kind", "note"),
            text=text,
            tags=tuple(row.get("tags") or ()),
            importance=float(row.get("importance", 0.5)),
            source=row.get("source", "jarvis"),
            created_at=_parse_time(row.get("created_at")),
            last_used_at=_parse_time(row.get("last_used_at")),
            hits=int(row.get("hits", 0)),
            namespace=row.get("namespace", "default"),
            embedding=row.get("embedding"),
        )

    def to_dict(self) -> dict:
        return {
            "checksum": self.checksum,
            "kind": self.kind,
            "content": compress_text(self.text),
            "tags": list(self.tags),
            "importance": self.importance,
            "source": self.source,
            "created_at": self.created_at,
            "last_used_at": self.last_used_at,
            "hits": self.hits,
            "namespace": self.namespace,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "MemoryRecord":
        return cls(
            checksum=data["checksum"],
            kind=data.get("kind", "note"),
            text=decompress_text(data["content"]),
            tags=tuple(data.get("tags") or ()),
            importance=float(data.get("importance", 0.5)),
            source=data.get("source", "jarvis"),
            created_at=float(data.get("created_at", time.time())),
            last_used_at=float(data.get("last_used_at", time.time())),
            hits=int(data.get("hits", 0)),
            namespace=data.get("namespace", "default"),
        )


def _iso(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def _parse_time(value: Any) -> float:
    if value is None:
        return time.time()
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).replace("Z", "+00:00")
    try:
        return datetime.datetime.fromisoformat(text).timestamp()
    except ValueError:
        return time.time()


class PersistentMemory:
    """Local-first memory with opportunistic Supabase synchronisation."""

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        namespace: str = "default",
        client: SupabaseClient | None = None,
        tau_hours: float = DEFAULT_TAU_HOURS,
        max_local: int = 5000,
    ) -> None:
        default_dir = os.environ.get("JARVIS_DATA_DIR", ".jarvis")
        self.path = Path(path) if path else Path(default_dir) / "persistent-memory.json"
        self.namespace = namespace
        self.tau_hours = float(tau_hours)
        self.max_local = int(max_local)
        self.client = client if client is not None else SupabaseClient()
        self._records: dict[str, MemoryRecord] = {}
        self._graph: Graph | None = None
        self._dirty: set[str] = set()
        self._graph_dirty = False
        self._last_sync: dict | None = None
        self._load_local()

    # -- local persistence ------------------------------------------------
    def _load_local(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for raw in data.get("memories", []):
            try:
                record = MemoryRecord.from_dict(raw)
            except (KeyError, ValueError, zlib.error):
                continue
            self._records[record.checksum] = record
        graph_data = data.get("graph")
        if graph_data:
            try:
                self._graph = Graph.from_dict(graph_data)
            except (KeyError, ValueError, TypeError):
                self._graph = None

    def flush(self) -> Path:
        """Write the whole store atomically; a crash cannot truncate it."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "format": FORMAT,
            "namespace": self.namespace,
            "updated_at": time.time(),
            "memories": [record.to_dict() for record in self._sorted_records()],
            "graph": self._graph.to_dict() if self._graph else None,
        }
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
        return self.path

    # -- memory -----------------------------------------------------------
    def remember(
        self,
        text: str,
        *,
        kind: str = "episodic",
        tags: Iterable[str] = (),
        importance: float = 0.5,
        source: str = "jarvis",
        embedding: list[float] | None = None,
    ) -> MemoryRecord:
        if not text.strip():
            raise ValueError("cannot remember empty text")
        digest = checksum(text, kind)
        existing = self._records.get(digest)
        if existing is not None:
            existing.hits += 1
            existing.last_used_at = time.time()
            existing.importance = min(1.0, max(existing.importance, float(importance)))
            existing.tags = tuple(dict.fromkeys(list(existing.tags) + list(tags)))
            self._dirty.add(digest)
            return existing
        record = MemoryRecord(
            checksum=digest,
            kind=kind,
            text=text.strip(),
            tags=tuple(dict.fromkeys(str(tag) for tag in tags)),
            importance=float(min(1.0, max(0.0, importance))),
            source=source,
            namespace=self.namespace,
            embedding=list(embedding) if embedding else None,
        )
        self._records[digest] = record
        self._dirty.add(digest)
        if len(self._records) > self.max_local:
            self._evict()
        return record

    def _evict(self) -> int:
        """Drop the weakest memories once the local cap is exceeded."""
        removable = sorted(
            self._records.values(), key=lambda record: (record.phi_weight(tau_hours=self.tau_hours), record.hits)
        )
        removed = 0
        for record in removable[: max(0, len(self._records) - self.max_local)]:
            self._records.pop(record.checksum, None)
            self._dirty.discard(record.checksum)
            removed += 1
        return removed

    def forget(self, digest: str) -> bool:
        return self._records.pop(digest, None) is not None

    def recall(self, query: str, *, limit: int = 5, now: float | None = None) -> list[MemoryRecord]:
        keys = _tokens(query)
        current = now if now is not None else time.time()
        scored: list[tuple[float, MemoryRecord]] = []
        for record in self._records.values():
            overlap = len(keys & _tokens(record.text + " " + " ".join(record.tags)))
            if keys and not overlap:
                continue
            score = (2.0 * overlap + record.phi_weight(current, self.tau_hours)) * (1.0 + 0.1 * math.log1p(record.hits))
            scored.append((score, record))
        scored.sort(key=lambda pair: (-pair[0], pair[1].checksum))
        out = [record for _, record in scored[:limit]]
        for record in out:
            record.hits += 1
            record.last_used_at = current
            self._dirty.add(record.checksum)
        return out

    def get(self, digest: str) -> MemoryRecord | None:
        return self._records.get(digest)

    def all(self, limit: int = 100) -> list[MemoryRecord]:
        return self._sorted_records()[:limit]

    def _sorted_records(self) -> list[MemoryRecord]:
        return sorted(self._records.values(), key=lambda record: (-record.created_at, record.checksum))

    def __len__(self) -> int:
        return len(self._records)

    # -- graph ------------------------------------------------------------
    def attach_graph(self, graph: Graph) -> None:
        self._graph = graph
        self._graph_dirty = True

    def graph(self) -> Graph:
        if self._graph is None:
            self._graph = Graph(self.namespace)
        return self._graph

    def save_graph(self, graph: Graph | None = None) -> None:
        if graph is not None:
            self._graph = graph
        self._graph_dirty = True
        self.flush()

    def load_graph(self) -> Graph:
        return self.graph()

    # -- sync -------------------------------------------------------------
    def sync(self, *, push: bool = True, pull: bool = True, limit: int = 200) -> dict:
        """Push local changes and pull remote ones; never raises on outage."""
        ready, why = self.client.available()
        report: dict[str, Any] = {
            "remote": why,
            "connected": ready,
            "pushed_memories": 0,
            "pulled_memories": 0,
            "pushed_nodes": 0,
            "pushed_edges": 0,
            "errors": [],
        }
        if not ready:
            report["errors"].append(f"offline: {why}")
            self._last_sync = report
            self.flush()
            return report

        try:
            if push and self._dirty:
                rows = [self._records[d].to_row(self.namespace) for d in sorted(self._dirty) if d in self._records]
                if rows:
                    self.client.upsert(MEMORY_TABLE, rows, on_conflict="namespace,checksum", returning=False)
                    report["pushed_memories"] = len(rows)
                    self._dirty.clear()
            if push and self._graph_dirty and self._graph is not None:
                nodes, edges = self._graph_rows(self._graph)
                if nodes:
                    self.client.upsert(
                        NODE_TABLE, nodes, on_conflict="namespace,node_id", returning=False
                    )
                    report["pushed_nodes"] = len(nodes)
                if edges:
                    self.client.upsert(
                        EDGE_TABLE, edges, on_conflict="namespace,source_id,target_id,kind", returning=False
                    )
                    report["pushed_edges"] = len(edges)
                self._graph_dirty = False
            if pull:
                remote = self.client.select(
                    MEMORY_TABLE,
                    filters={"namespace": self.namespace},
                    order="created_at.desc",
                    limit=limit,
                )
                merged = 0
                for row in remote:
                    record = MemoryRecord.from_row(row)
                    local = self._records.get(record.checksum)
                    if local is None:
                        self._records[record.checksum] = record
                        merged += 1
                    else:
                        local.hits = max(local.hits, record.hits)
                        local.last_used_at = max(local.last_used_at, record.last_used_at)
                report["pulled_memories"] = merged
        except (SupabaseError, SupabaseUnavailable) as exc:
            report["connected"] = False
            report["errors"].append(str(exc))

        self.flush()
        self._last_sync = report
        return report

    def _graph_rows(self, graph: Graph) -> tuple[list[dict], list[dict]]:
        nodes = [
            {
                "namespace": self.namespace,
                "node_id": node.id,
                "kind": node.kind,
                "label": node.label,
                "weight": float(node.weight),
                "meta": node.meta,
            }
            for node in graph.nodes()
        ]
        edges = [
            {
                "namespace": self.namespace,
                "source_id": edge.source,
                "target_id": edge.target,
                "kind": edge.kind,
                "weight": float(edge.weight),
            }
            for edge in graph.edges()
        ]
        return nodes, edges

    def pull_graph(self, namespace: str | None = None) -> Graph:
        """Rebuild a graph from Supabase; empty graph when offline."""
        space = namespace or self.namespace
        graph = Graph(space)
        ready, _ = self.client.available()
        if not ready:
            return graph
        try:
            nodes = self.client.select(NODE_TABLE, filters={"namespace": space}, limit=5000)
            edges = self.client.select(EDGE_TABLE, filters={"namespace": space}, limit=20000)
        except (SupabaseError, SupabaseUnavailable):
            return graph
        for row in nodes:
            graph.add_node(
                row["node_id"],
                kind=row.get("kind", "concept"),
                label=row.get("label", ""),
                weight=float(row.get("weight", 1.0)),
                meta=row.get("meta") or {},
            )
        for row in edges:
            graph.add_edge(
                row["source_id"],
                row["target_id"],
                float(row.get("weight", 1.0)),
                row.get("kind", "related"),
            )
        self._graph = graph
        return graph

    # -- reporting --------------------------------------------------------
    def stats(self) -> dict:
        ready, why = self.client.available()
        kinds: dict[str, int] = {}
        for record in self._records.values():
            kinds[record.kind] = kinds.get(record.kind, 0) + 1
        graph = self._graph
        return {
            "namespace": self.namespace,
            "path": str(self.path),
            "memories": len(self._records),
            "dirty": len(self._dirty),
            "kinds": dict(sorted(kinds.items())),
            "graph_nodes": len(graph) if graph else 0,
            "graph_dirty": self._graph_dirty,
            "remote": {"available": ready, "detail": why},
            "last_sync": self._last_sync,
            "decay": {"phi": round(PHI, 6), "tau_hours": self.tau_hours, "one_step": round(decay(1.0, 1), 6)},
        }
