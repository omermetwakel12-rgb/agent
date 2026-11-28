"""Unified tool descriptor shared by every provider in the ecosystem."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


class CostTier(str, Enum):
    FREE = "free"
    FREE_QUOTA = "free_quota"
    PAID = "paid"


class Trust(str, Enum):
    VERIFIED = "verified"
    DECLARED = "declared"
    UNVERIFIED = "unverified"
    UNTRUSTED = "untrusted"


DANGEROUS_PERMISSIONS = frozenset({"fs.write", "network.write", "process.exec", "device.control", "payment"})


@dataclass(frozen=True)
class CostInfo:
    tier: CostTier = CostTier.FREE
    quota: str | None = None
    note: str = ""

    def to_dict(self) -> dict:
        return {"tier": self.tier.value, "quota": self.quota, "note": self.note}


@dataclass(frozen=True)
class ToolDescriptor:
    provider: str
    name: str
    description: str
    input_schema: dict = field(default_factory=dict)
    output_schema: dict = field(default_factory=dict)
    auth: str = "none"
    permissions: tuple[str, ...] = ()
    cost: CostInfo = CostInfo()
    rate_limit: str | None = None
    trust: Trust = Trust.DECLARED
    source: str = ""
    last_validated: str | None = None
    tags: tuple[str, ...] = ()
    handler: Callable[..., Any] | None = field(default=None, compare=False, repr=False)

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.name}"

    @property
    def fingerprint(self) -> str:
        payload = json.dumps(
            {"name": self.name, "input": self.input_schema, "output": self.output_schema},
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode()).hexdigest()[:16]

    @property
    def dangerous(self) -> bool:
        return bool(DANGEROUS_PERMISSIONS.intersection(self.permissions))

    def to_index(self) -> dict:
        """Compact form injected into a model prompt; no full schemas."""
        return {
            "key": self.key,
            "name": self.name,
            "provider": self.provider,
            "description": self.description,
            "tags": list(self.tags),
            "cost": self.cost.tier.value,
            "trust": self.trust.value,
        }

    def to_dict(self) -> dict:
        return {
            "provider": self.provider,
            "name": self.name,
            "key": self.key,
            "description": self.description,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "auth": self.auth,
            "permissions": list(self.permissions),
            "cost": self.cost.to_dict(),
            "rate_limit": self.rate_limit,
            "trust": self.trust.value,
            "source": self.source,
            "last_validated": self.last_validated,
            "tags": list(self.tags),
            "dangerous": self.dangerous,
            "fingerprint": self.fingerprint,
        }


@dataclass(frozen=True)
class ToolCall:
    key: str
    arguments: dict


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: Any = None
    error: str = ""
    duration_s: float = 0.0
    truncated: bool = False
