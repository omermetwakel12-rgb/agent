"""One registry for every capability: OpenHands, CLI-Anything, API-Anything,
MCP, browser, Android, files, coding, research, memory, skills and user APIs.

Design constraints:
* Deduplicate: the same operation discovered twice is registered once.
* Do not stuff every schema into a prompt: ``index()`` is compact and
  ``describe()`` loads a full schema on demand.
* Rank with lexical relevance plus trust, cost and reliability signals.
"""

from __future__ import annotations

import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field

from .policy import Decision, PermissionPolicy, ZeroCostPolicy
from .schema import CostTier, ToolDescriptor, ToolResult, Trust

_TOKEN = re.compile(r"[a-z0-9_\u0600-\u06FF]+", re.IGNORECASE)

_TRUST_SCORE = {
    Trust.VERIFIED: 1.0,
    Trust.DECLARED: 0.75,
    Trust.UNVERIFIED: 0.45,
    Trust.UNTRUSTED: 0.0,
}
_COST_SCORE = {CostTier.FREE: 1.0, CostTier.FREE_QUOTA: 0.8, CostTier.PAID: 0.3}


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text)]


@dataclass
class _Stats:
    calls: int = 0
    failures: int = 0
    total_ms: float = 0.0
    last_used: float = 0.0

    @property
    def reliability(self) -> float:
        if not self.calls:
            return 0.6
        return max(0.0, 1.0 - self.failures / self.calls)

    def to_dict(self) -> dict:
        return {
            "calls": self.calls,
            "failures": self.failures,
            "avg_ms": round(self.total_ms / self.calls, 1) if self.calls else None,
            "reliability": round(self.reliability, 3),
        }


@dataclass(frozen=True)
class RegistrationResult:
    status: str
    key: str
    detail: str = ""


@dataclass
class UnifiedToolRegistry:
    cost_policy: ZeroCostPolicy = field(default_factory=ZeroCostPolicy)
    permission_policy: PermissionPolicy = field(default_factory=PermissionPolicy)

    _tools: dict[str, ToolDescriptor] = field(default_factory=dict)
    _by_fingerprint: dict[str, str] = field(default_factory=dict)
    _stats: dict[str, _Stats] = field(default_factory=dict)
    _df: Counter = field(default_factory=Counter)

    # ---------------------------------------------------------------- register
    def register(self, tool: ToolDescriptor) -> RegistrationResult:
        existing_key = self._by_fingerprint.get(tool.fingerprint)
        if existing_key and existing_key != tool.key:
            existing = self._tools[existing_key]
            if _TRUST_SCORE[tool.trust] > _TRUST_SCORE[existing.trust]:
                del self._tools[existing_key]
                self._tools[tool.key] = tool
                self._by_fingerprint[tool.fingerprint] = tool.key
                return RegistrationResult("replaced", tool.key, f"higher trust than {existing_key}")
            return RegistrationResult("duplicate", existing_key, f"same schema as {existing_key}")
        if tool.key in self._tools:
            self._tools[tool.key] = tool
            self._by_fingerprint[tool.fingerprint] = tool.key
            return RegistrationResult("updated", tool.key)
        self._tools[tool.key] = tool
        self._by_fingerprint[tool.fingerprint] = tool.key
        for term in set(tokenize(f"{tool.name} {tool.description} {' '.join(tool.tags)}")):
            self._df[term] += 1
        return RegistrationResult("registered", tool.key)

    def unregister(self, key: str) -> bool:
        tool = self._tools.pop(key, None)
        if not tool:
            return False
        self._by_fingerprint.pop(tool.fingerprint, None)
        self._stats.pop(key, None)
        return True

    # ------------------------------------------------------------------ lookup
    def get(self, key: str) -> ToolDescriptor | None:
        return self._tools.get(key)

    def describe(self, key: str) -> dict | None:
        tool = self._tools.get(key)
        return tool.to_dict() if tool else None

    def all(self) -> list[ToolDescriptor]:
        return list(self._tools.values())

    def index(self, *, free_only: bool = True) -> list[dict]:
        out = []
        for tool in self._tools.values():
            if free_only and tool.cost.tier is CostTier.PAID:
                continue
            if not self.permission_policy.check(tool).allowed:
                continue
            out.append(tool.to_index())
        return out

    # ------------------------------------------------------------------ search
    def search(self, query: str, *, limit: int = 8, free_only: bool = True) -> list[dict]:
        terms = tokenize(query)
        if not terms:
            return []
        n = max(1, len(self._tools))
        scored: list[tuple[float, ToolDescriptor]] = []
        for tool in self._tools.values():
            if free_only and tool.cost.tier is CostTier.PAID:
                continue
            if not self.permission_policy.check(tool).allowed:
                continue
            haystack = f"{tool.name} {tool.description} {' '.join(tool.tags)}"
            doc = Counter(tokenize(haystack))
            score = 0.0
            for term in terms:
                if doc[term]:
                    df = self._df.get(term, 0) or 1
                    idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                    score += idf * (doc[term] / (doc[term] + 1.2))
                elif term in tool.name.lower():
                    score += 0.5
            if score <= 0:
                continue
            stats = self._stats.get(tool.key, _Stats())
            score *= 0.6 + 0.25 * _TRUST_SCORE[tool.trust] + 0.1 * _COST_SCORE[tool.cost.tier] + 0.05 * stats.reliability
            scored.append((score, tool))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            {**tool.to_index(), "score": round(score, 3), "stats": self._stats.get(tool.key, _Stats()).to_dict()}
            for score, tool in scored[:limit]
        ]

    # ------------------------------------------------------------------ policy
    def check(self, key: str) -> Decision:
        tool = self._tools.get(key)
        if not tool:
            return Decision(False, f"unknown tool '{key}'")
        for decision in (self.permission_policy.check(tool), self.cost_policy.check(tool)):
            if not decision.allowed:
                return decision
        return Decision(True, "allowed")

    # ---------------------------------------------------------------- analytics
    def record_call(self, key: str, result: ToolResult) -> None:
        stats = self._stats.setdefault(key, _Stats())
        stats.calls += 1
        stats.total_ms += result.duration_s * 1000.0
        stats.last_used = time.time()
        if not result.ok:
            stats.failures += 1

    def analytics(self) -> dict:
        return {key: stats.to_dict() for key, stats in self._stats.items()}

    def stats(self) -> dict:
        providers = Counter(t.provider for t in self._tools.values())
        return {
            "tools": len(self._tools),
            "providers": dict(providers),
            "free": sum(1 for t in self._tools.values() if t.cost.tier is CostTier.FREE),
            "paid": sum(1 for t in self._tools.values() if t.cost.tier is CostTier.PAID),
            "dangerous": sum(1 for t in self._tools.values() if t.dangerous),
        }
