"""Zero-cost policy and permission gating.

Nothing paid runs by default. A free open-source model is not the same as free
inference, so the tier records where the money would be spent.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .schema import CostTier, ToolDescriptor, Trust


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str


class ZeroCostPolicy:
    def __init__(
        self,
        *,
        allow_paid: bool = False,
        allow_free_quota: bool = True,
        allowed_providers: frozenset[str] | None = None,
    ) -> None:
        self.allow_paid = allow_paid
        self.allow_free_quota = allow_free_quota
        self.allowed_providers = allowed_providers

    def check(self, tool: ToolDescriptor) -> Decision:
        if self.allowed_providers is not None and tool.provider not in self.allowed_providers:
            return Decision(False, f"provider '{tool.provider}' is not in the allowlist")
        if tool.cost.tier is CostTier.PAID and not self.allow_paid:
            return Decision(False, f"'{tool.key}' is paid and the zero-cost policy blocks it")
        if tool.cost.tier is CostTier.FREE_QUOTA and not self.allow_free_quota:
            return Decision(False, f"'{tool.key}' consumes a free quota that is disabled")
        return Decision(True, "cost policy satisfied")


class PermissionPolicy:
    """Least privilege: a tool needs every declared permission granted.

    ``granted=None`` means no restriction was configured (used by read-only
    registries and tests); an explicit set is enforced strictly.
    """

    def __init__(self, granted: set[str] | None = None, *, deny_untrusted: bool = True) -> None:
        self.granted = granted
        self.deny_untrusted = deny_untrusted

    def check(self, tool: ToolDescriptor) -> Decision:
        if self.deny_untrusted and tool.trust is Trust.UNTRUSTED:
            return Decision(False, f"'{tool.key}' is untrusted")
        if self.granted is None:
            return Decision(True, "no permission restriction configured")
        missing = [p for p in tool.permissions if p not in self.granted]
        if missing:
            return Decision(False, f"missing permissions: {', '.join(missing)}")
        return Decision(True, "permissions satisfied")


ApprovalFn = Callable[[ToolDescriptor, dict], bool]


def require_approval(tool: ToolDescriptor, arguments: dict, approve: ApprovalFn | None) -> Decision:
    if not tool.dangerous:
        return Decision(True, "no approval needed")
    if approve is None:
        return Decision(False, f"'{tool.key}' is dangerous and no approval channel is configured")
    if approve(tool, arguments):
        return Decision(True, "approved")
    return Decision(False, "user denied approval")
