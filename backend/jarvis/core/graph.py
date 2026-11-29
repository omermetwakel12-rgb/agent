"""Lightweight topological graph engine for code, tools and memory concepts.

Design constraints:

* low RAM: slotted records, plain dicts, no recursion on deep graphs, no deps
* deterministic: every ordering is sorted, so tests and sync diffs stay stable
* portable: the core imports only ``json``, ``collections``, ``math`` and
  ``hashlib``; the optional code scanner pulls in ``ast``/``os`` lazily so a
  stripped-down runtime can still use the graph itself.

Relevance follows the golden ratio. Each hop away from the origin multiplies the
score by 1/phi (~0.618), so a direct neighbour is worth 62% of the origin and a
two-hop neighbour 38% - close to how attention spreads over related context,
and cheap to compute on a small graph.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import deque
from dataclasses import dataclass, field

PHI = (1.0 + math.sqrt(5.0)) / 2.0
INV_PHI = 1.0 / PHI

GRAPH_FORMAT = 1


class CycleError(ValueError):
    """Raised when a topological order is requested from a cyclic graph."""

    def __init__(self, cycle: list[str]) -> None:
        self.cycle = cycle
        super().__init__("dependency cycle: " + " -> ".join(cycle))


@dataclass(slots=True)
class Node:
    id: str
    kind: str = "concept"
    label: str = ""
    weight: float = 1.0
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "weight": round(self.weight, 6),
            "meta": self.meta,
        }


@dataclass(slots=True)
class Edge:
    source: str
    target: str
    weight: float = 1.0
    kind: str = "related"

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "target": self.target,
            "weight": round(self.weight, 6),
            "kind": self.kind,
        }


def decay(weight: float, hops: int) -> float:
    """Score of an edge weight after ``hops`` golden-ratio decay steps."""
    if hops < 0:
        raise ValueError("hops must be >= 0")
    return float(weight) * (INV_PHI**hops)


class Graph:
    """Directed weighted graph with dependency and relevance helpers."""

    def __init__(self, namespace: str = "default") -> None:
        self.namespace = namespace
        self._nodes: dict[str, Node] = {}
        self._out: dict[str, dict[str, Edge]] = {}
        self._in: dict[str, dict[str, Edge]] = {}

    # -- construction -----------------------------------------------------
    def add_node(
        self,
        node_id: str,
        kind: str = "concept",
        label: str = "",
        weight: float = 1.0,
        meta: dict | None = None,
    ) -> Node:
        if not node_id:
            raise ValueError("node id must not be empty")
        if weight <= 0:
            raise ValueError(f"node weight must be positive, got {weight}")
        node = self._nodes.get(node_id)
        if node is None:
            node = Node(node_id, kind, label or node_id, float(weight), dict(meta or {}))
            self._nodes[node_id] = node
            self._out.setdefault(node_id, {})
            self._in.setdefault(node_id, {})
            return node
        if kind and kind != "unknown":
            node.kind = kind
        if label:
            node.label = label
        node.weight = max(node.weight, float(weight))
        if meta:
            node.meta.update(meta)
        return node

    def add_edge(
        self,
        source: str,
        target: str,
        weight: float = 1.0,
        kind: str = "related",
        *,
        ensure_nodes: bool = True,
    ) -> Edge:
        if weight <= 0:
            raise ValueError(f"edge weight must be positive, got {weight}")
        for node_id in (source, target):
            if node_id not in self._nodes:
                if not ensure_nodes:
                    raise KeyError(f"unknown node '{node_id}'")
                self.add_node(node_id, kind="unknown")
        edge = Edge(source, target, float(weight), kind)
        self._out[source][target] = edge
        self._in[target][source] = edge
        return edge

    def remove_edge(self, source: str, target: str) -> bool:
        edge = self._out.get(source, {}).pop(target, None)
        self._in.get(target, {}).pop(source, None)
        return edge is not None

    def remove_node(self, node_id: str) -> bool:
        if node_id not in self._nodes:
            return False
        for target in list(self._out.get(node_id, {})):
            self.remove_edge(node_id, target)
        for source in list(self._in.get(node_id, {})):
            self.remove_edge(source, node_id)
        self._out.pop(node_id, None)
        self._in.pop(node_id, None)
        self._nodes.pop(node_id, None)
        return True

    # -- inspection -------------------------------------------------------
    def has_node(self, node_id: str) -> bool:
        return node_id in self._nodes

    def has_edge(self, source: str, target: str) -> bool:
        return target in self._out.get(source, {})

    def node(self, node_id: str) -> Node:
        return self._nodes[node_id]

    def nodes(self) -> list[Node]:
        return [self._nodes[k] for k in sorted(self._nodes)]

    def edges(self) -> list[Edge]:
        out: list[Edge] = []
        for source in sorted(self._out):
            for target in sorted(self._out[source]):
                out.append(self._out[source][target])
        return out

    def __len__(self) -> int:
        return len(self._nodes)

    def _successors(self, node_id: str, kinds: frozenset[str] | None = None) -> list[str]:
        edges = self._out.get(node_id, {})
        targets = [t for t, e in edges.items() if kinds is None or e.kind in kinds]
        return sorted(targets)

    def neighbours(
        self, node_id: str, kinds: frozenset[str] | None = None
    ) -> list[tuple[str, float]]:
        edges = self._out.get(node_id, {})
        pairs = [
            (target, edge.weight)
            for target, edge in edges.items()
            if kinds is None or edge.kind in kinds
        ]
        pairs.sort(key=lambda pair: (-pair[1], pair[0]))
        return pairs

    # -- dependencies -----------------------------------------------------
    def dependencies(self, node_id: str, kinds: frozenset[str] | None = None) -> list[str]:
        """Nodes ``node_id`` points at (what it needs)."""
        return self._successors(node_id, kinds)

    def dependents(self, node_id: str, kinds: frozenset[str] | None = None) -> list[str]:
        """Nodes that point at ``node_id`` (what would break if it changes)."""
        edges = self._in.get(node_id, {})
        sources = [s for s, e in edges.items() if kinds is None or e.kind in kinds]
        return sorted(sources)

    def topological_order(self, kinds: frozenset[str] | None = None) -> list[str]:
        """Kahn's algorithm; raises :class:`CycleError` instead of guessing."""
        indegree = {node_id: 0 for node_id in self._nodes}
        for source in self._nodes:
            for target in self._successors(source, kinds):
                indegree[target] += 1
        ready = deque(sorted(n for n, d in indegree.items() if d == 0))
        order: list[str] = []
        while ready:
            node_id = ready.popleft()
            order.append(node_id)
            for target in self._successors(node_id, kinds):
                indegree[target] -= 1
                if indegree[target] == 0:
                    ready.append(target)
        if len(order) != len(self._nodes):
            cycles = self.find_cycles(limit=1)
            raise CycleError(cycles[0] if cycles else sorted(n for n, d in indegree.items() if d > 0))
        return order

    def layers(self, kinds: frozenset[str] | None = None) -> list[list[str]]:
        """Topological levels: everything in a layer can run in parallel."""
        indegree = {node_id: 0 for node_id in self._nodes}
        for source in self._nodes:
            for target in self._successors(source, kinds):
                indegree[target] += 1
        current = sorted(n for n, d in indegree.items() if d == 0)
        out: list[list[str]] = []
        while current:
            out.append(current)
            nxt: list[str] = []
            for node_id in current:
                for target in self._successors(node_id, kinds):
                    indegree[target] -= 1
                    if indegree[target] == 0:
                        nxt.append(target)
            current = sorted(nxt)
        if sum(len(layer) for layer in out) != len(self._nodes):
            cycles = self.find_cycles(limit=1)
            raise CycleError(cycles[0] if cycles else [])
        return out

    def find_cycles(self, limit: int = 16) -> list[list[str]]:
        """Iterative DFS; each cycle is returned as ``[a, b, ..., a]``."""
        white, gray, black = 0, 1, 2
        color: dict[str, int] = {}
        cycles: list[list[str]] = []
        for root in sorted(self._nodes):
            if color.get(root, white) != white:
                continue
            color[root] = gray
            path = [root]
            stack: list[str] = [root]
            iterators = {root: iter(self._successors(root))}
            while stack and len(cycles) < limit:
                node_id = stack[-1]
                nxt = next(iterators[node_id], None)
                if nxt is None:
                    color[node_id] = black
                    stack.pop()
                    path.pop()
                    iterators.pop(node_id, None)
                    continue
                state = color.get(nxt, white)
                if state == gray:
                    start = path.index(nxt) if nxt in path else 0
                    cycles.append(path[start:] + [nxt])
                elif state == white:
                    color[nxt] = gray
                    path.append(nxt)
                    iterators[nxt] = iter(self._successors(nxt))
                    stack.append(nxt)
        return cycles

    def is_acyclic(self) -> bool:
        return not self.find_cycles(limit=1)

    # -- relevance --------------------------------------------------------
    def relevance(
        self,
        origin: str,
        *,
        max_depth: int = 3,
        limit: int | None = None,
        min_score: float = 1e-4,
        kinds: frozenset[str] | None = None,
    ) -> list[tuple[str, float]]:
        """Rank nodes by golden-ratio decayed proximity to ``origin``.

        A neighbour scores ``score(parent) * edge_weight * (1/phi)``. Breadth
        first, keeping the best score per node, so closer paths win.
        """
        if origin not in self._nodes:
            raise KeyError(f"unknown node '{origin}'")
        scores: dict[str, float] = {origin: float(self._nodes[origin].weight)}
        depth = {origin: 0}
        queue: deque[str] = deque([origin])
        while queue:
            node_id = queue.popleft()
            node_depth = depth[node_id]
            if node_depth >= max_depth:
                continue
            base = scores[node_id]
            for target, weight in self.neighbours(node_id, kinds):
                candidate = base * weight * INV_PHI
                if candidate < min_score:
                    continue
                if candidate > scores.get(target, 0.0):
                    scores[target] = candidate
                    depth[target] = node_depth + 1
                    queue.append(target)
        ranked = [(node_id, round(score, 6)) for node_id, score in scores.items() if node_id != origin]
        ranked.sort(key=lambda pair: (-pair[1], pair[0]))
        if limit is not None:
            ranked = ranked[:limit]
        return ranked

    def route(self, start: str, goal: str, kinds: frozenset[str] | None = None) -> list[str] | None:
        """Cheapest path by ``1/weight`` (heavier edges are cheaper to follow)."""
        if start not in self._nodes or goal not in self._nodes:
            raise KeyError("both endpoints must exist")
        infinity = float("inf")
        cost: dict[str, float] = {node_id: infinity for node_id in self._nodes}
        previous: dict[str, str] = {}
        cost[start] = 0.0
        pending = set(self._nodes)
        while pending:
            node_id = min(pending, key=lambda candidate: (cost[candidate], candidate))
            if cost[node_id] == infinity:
                break
            pending.discard(node_id)
            if node_id == goal:
                break
            for target, weight in self.neighbours(node_id, kinds):
                step = 1.0 / weight
                if cost[node_id] + step < cost[target]:
                    cost[target] = cost[node_id] + step
                    previous[target] = node_id
        if cost[goal] == infinity:
            return None
        path = [goal]
        while path[-1] != start:
            path.append(previous[path[-1]])
        return list(reversed(path))

    # -- serialisation ----------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "format": GRAPH_FORMAT,
            "namespace": self.namespace,
            "nodes": [node.to_dict() for node in self.nodes()],
            "edges": [edge.to_dict() for edge in self.edges()],
        }

    def to_json(self, *, indent: int | None = None) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True, indent=indent)

    @classmethod
    def from_dict(cls, data: dict) -> "Graph":
        graph = cls(namespace=data.get("namespace", "default"))
        for raw in data.get("nodes", []):
            graph.add_node(
                raw["id"],
                kind=raw.get("kind", "concept"),
                label=raw.get("label", ""),
                weight=float(raw.get("weight", 1.0)),
                meta=raw.get("meta") or {},
            )
        for raw in data.get("edges", []):
            graph.add_edge(
                raw["source"],
                raw["target"],
                float(raw.get("weight", 1.0)),
                raw.get("kind", "related"),
            )
        return graph

    @classmethod
    def from_json(cls, text: str) -> "Graph":
        return cls.from_dict(json.loads(text))

    def fingerprint(self) -> str:
        """Stable hash of the graph content; used to skip no-op syncs."""
        payload = json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def merge(self, other: "Graph", *, overwrite_weights: bool = False) -> dict:
        added_nodes = added_edges = 0
        for node in other.nodes():
            existing = self._nodes.get(node.id)
            if existing is None:
                self.add_node(node.id, node.kind, node.label, node.weight, dict(node.meta))
                added_nodes += 1
            elif overwrite_weights and node.weight > existing.weight:
                existing.weight = node.weight
        for edge in other.edges():
            current = self._out.get(edge.source, {}).get(edge.target)
            if current is None:
                self.add_edge(edge.source, edge.target, edge.weight, edge.kind)
                added_edges += 1
            elif overwrite_weights and edge.weight > current.weight:
                current.weight = edge.weight
        return {"nodes": added_nodes, "edges": added_edges}

    def stats(self) -> dict:
        by_kind: dict[str, int] = {}
        for node in self._nodes.values():
            by_kind[node.kind] = by_kind.get(node.kind, 0) + 1
        edge_kinds: dict[str, int] = {}
        for edge in self.edges():
            edge_kinds[edge.kind] = edge_kinds.get(edge.kind, 0) + 1
        nodes = len(self._nodes)
        possible = nodes * (nodes - 1)
        edges = len(self.edges())
        return {
            "namespace": self.namespace,
            "nodes": nodes,
            "edges": edges,
            "density": round(edges / possible, 4) if possible else 0.0,
            "node_kinds": dict(sorted(by_kind.items())),
            "edge_kinds": dict(sorted(edge_kinds.items())),
            "acyclic": self.is_acyclic(),
            "fingerprint": self.fingerprint(),
        }

    # -- code indexing ----------------------------------------------------
    def index_codebase(
        self,
        root_dir: str,
        *,
        include_tests: bool = True,
        max_files: int = 2000,
        max_file_bytes: int = 400_000,
    ) -> dict:
        """Map functions, classes and imports of a Python tree into the graph.

        ``ast`` and ``os`` are imported here rather than at module scope so the
        core engine stays usable in a runtime without a filesystem.
        """
        import ast
        import os

        skip_dirs = {
            ".git",
            ".venv",
            "venv",
            "__pycache__",
            ".pytest_cache",
            "node_modules",
            "build",
            "dist",
            ".gradle",
            ".toolchain",
            ".idea",
            ".mypy_cache",
            ".ruff_cache",
            "site-packages",
        }

        files: list[str] = []
        skipped: list[str] = []
        errors: list[dict] = []
        done = False
        for current, dirs, names in os.walk(root_dir):
            dirs[:] = sorted(d for d in dirs if d not in skip_dirs and not d.startswith("."))
            for name in sorted(names):
                if not name.endswith(".py"):
                    continue
                full = os.path.join(current, name)
                rel = os.path.relpath(full, root_dir).replace(os.sep, "/")
                if not include_tests and ("/tests/" in f"/{rel}" or name.startswith("test_")):
                    continue
                try:
                    if os.path.getsize(full) > max_file_bytes:
                        skipped.append(rel)
                        continue
                except OSError as exc:
                    errors.append({"path": rel, "error": str(exc)})
                    continue
                files.append(full)
                if len(files) >= max_files:
                    done = True
                    break
            if done:
                break

        def module_name(rel_path: str) -> str:
            stem = rel_path[:-3] if rel_path.endswith(".py") else rel_path
            parts = [part for part in stem.split("/") if part]
            if parts and parts[-1] == "__init__":
                parts = parts[:-1]
            return ".".join(parts) if parts else "<root>"

        parsed: list[dict] = []
        for full in files:
            rel = os.path.relpath(full, root_dir).replace(os.sep, "/")
            try:
                with open(full, "rb") as handle:
                    source = handle.read()
            except OSError as exc:
                errors.append({"path": rel, "error": str(exc)})
                continue
            try:
                tree = ast.parse(source, filename=rel)
            except SyntaxError as exc:
                errors.append({"path": rel, "error": f"syntax error line {exc.lineno}: {exc.msg}"})
                continue
            functions: list[str] = []
            classes: dict[str, list[str]] = {}
            imports: list[tuple[str, int]] = []
            calls: list[tuple[str, str]] = []
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    functions.append(node.name)
                elif isinstance(node, ast.ClassDef):
                    classes[node.name] = [
                        child.name
                        for child in node.body
                        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                    ]
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.append((alias.name, 0))
                elif isinstance(node, ast.ImportFrom):
                    imports.append((node.module or "", node.level or 0))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    calls.append((node.func.id, node.func.id))
            parsed.append(
                {
                    "rel": rel,
                    "module": module_name(rel),
                    "digest": hashlib.sha256(source).hexdigest()[:16],
                    "functions": functions,
                    "classes": classes,
                    "imports": imports,
                    "calls": calls,
                }
            )

        known_modules = {entry["module"] for entry in parsed}
        for entry in parsed:
            module_id = f"mod:{entry['module']}"
            self.add_node(
                module_id,
                kind="module",
                label=entry["rel"],
                weight=1.0,
                meta={"path": entry["rel"], "sha": entry["digest"]},
            )
            local_names = set(entry["functions"]) | set(entry["classes"])
            for name in entry["functions"]:
                fn_id = f"fn:{entry['module']}.{name}"
                self.add_node(fn_id, kind="function", label=name, weight=0.9, meta={"path": entry["rel"]})
                self.add_edge(module_id, fn_id, 1.0, "contains")
            for class_name, methods in entry["classes"].items():
                cls_id = f"cls:{entry['module']}.{class_name}"
                self.add_node(
                    cls_id,
                    kind="class",
                    label=class_name,
                    weight=1.0,
                    meta={"path": entry["rel"], "methods": len(methods)},
                )
                self.add_edge(module_id, cls_id, 1.0, "contains")
                for method in methods:
                    fn_id = f"fn:{entry['module']}.{class_name}.{method}"
                    self.add_node(
                        fn_id,
                        kind="method",
                        label=f"{class_name}.{method}",
                        weight=0.8,
                        meta={"path": entry["rel"]},
                    )
                    self.add_edge(cls_id, fn_id, 1.0, "contains")
            for module, level in entry["imports"]:
                target = module
                if level:
                    package = entry["module"].split(".")
                    if package and not entry["rel"].endswith("__init__.py"):
                        package = package[:-1]
                    keep = max(0, len(package) - (level - 1))
                    base = ".".join(package[:keep])
                    target = f"{base}.{module}".strip(".") if module else base
                if target in known_modules:
                    self.add_edge(module_id, f"mod:{target}", 1.0, "imports")
                elif target:
                    top = target.split(".")[0]
                    ext_id = f"ext:{top}"
                    if ext_id not in self._nodes:
                        self.add_node(ext_id, kind="external", label=top, weight=0.4)
                    self.add_edge(module_id, ext_id, 0.5, "imports_external")
            for _caller, callee in entry["calls"]:
                if callee not in local_names:
                    continue
                target = f"fn:{entry['module']}.{callee}"
                if target not in self._nodes:
                    target = f"cls:{entry['module']}.{callee}"
                if target in self._nodes:
                    self.add_edge(module_id, target, 0.8, "calls")

        return {
            "root": root_dir,
            "files_scanned": len(parsed),
            "files_skipped": len(skipped),
            "nodes": len(self._nodes),
            "edges": len(self.edges()),
            "node_kinds": self.stats()["node_kinds"],
            "errors": errors,
            "skipped": skipped[:20],
        }
