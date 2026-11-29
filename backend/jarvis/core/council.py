"""Dynamic councils: the adjudication layer every step must pass.

A council is not a debating society of language models. It is a roster of
deterministic specialists, each of which can approve, reject or abstain on a
proposed step with a written reason. The roster is assembled per proposal, so a
read-only memory lookup is reviewed by two members while a workspace write is
reviewed by five.

Members reuse the policies that already gate tool execution
(``ZeroCostPolicy``, ``PermissionPolicy``) rather than re-implementing them, so
a step cannot be approved here and rejected by the executor later for a
different reason.

Standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Protocol, Sequence

from ..tools.policy import PermissionPolicy, ZeroCostPolicy
from ..tools.schema import DANGEROUS_PERMISSIONS, CostInfo, CostTier, ToolDescriptor

__all__ = [
    "COST_TIERS",
    "CapabilityMember",
    "CouncilVerdict",
    "DynamicCouncil",
    "Proposal",
    "ReviewMember",
    "Vote",
    "VotingMember",
    "DEFAULT_MEMBERS",
    "assemble",
]

COST_TIERS = tuple(tier.value for tier in CostTier)


@dataclass(frozen=True)
class Proposal:
    """One planned step, described well enough for a council to judge it."""

    step_id: str
    kind: str
    description: str
    capabilities: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()
    cost: str = CostTier.FREE.value
    provider: str = "jarvis"
    destructive: bool = False
    args: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.cost not in COST_TIERS:
            raise ValueError(f"unknown cost tier '{self.cost}'")

    @property
    def dangerous_permissions(self) -> frozenset[str]:
        return frozenset(self.permissions) & DANGEROUS_PERMISSIONS

    @property
    def mutates(self) -> bool:
        return "fs.write" in self.permissions or "network.write" in self.permissions

    def as_tool(self) -> ToolDescriptor:
        """Reuse the tool registry's descriptor so the same policies apply."""
        return ToolDescriptor(
            provider=self.provider,
            name=self.kind,
            description=self.description,
            permissions=tuple(self.permissions),
            cost=CostInfo(tier=CostTier(self.cost)),
        )

    def to_dict(self) -> dict:
        return {
            "step_id": self.step_id,
            "kind": self.kind,
            "description": self.description,
            "capabilities": list(self.capabilities),
            "permissions": list(self.permissions),
            "cost": self.cost,
            "provider": self.provider,
            "destructive": self.destructive,
        }


@dataclass(frozen=True)
class Vote:
    member: str
    approve: bool | None  # None means abstain
    weight: float
    reason: str

    def to_dict(self) -> dict:
        return {
            "member": self.member,
            "approve": self.approve,
            "weight": round(self.weight, 3),
            "reason": self.reason,
        }


class VotingMember(Protocol):
    name: str

    def applies_to(self, proposal: Proposal) -> bool: ...

    def vote(self, proposal: Proposal, context: Mapping[str, object]) -> Vote: ...


@dataclass(frozen=True)
class CouncilVerdict:
    step_id: str
    approved: bool
    quorum_met: bool
    members: tuple[str, ...]
    votes: tuple[Vote, ...]
    blockers: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "step_id": self.step_id,
            "approved": self.approved,
            "quorum_met": self.quorum_met,
            "members": list(self.members),
            "votes": [vote.to_dict() for vote in self.votes],
            "blockers": list(self.blockers),
        }


class ReviewMember:
    """Approves read-only work while the cost and permission policies allow it."""

    name = "review"
    weight = 1.0

    def applies_to(self, proposal: Proposal) -> bool:
        return True

    def vote(self, proposal: Proposal, context: Mapping[str, object]) -> Vote:
        raise NotImplementedError


class CapabilityMember(ReviewMember):
    """Rejects steps asking for capabilities the process cannot actually run."""

    name = "capability"
    weight = 1.5

    def __init__(self, available: Iterable[str]) -> None:
        self.available = frozenset(available)

    def vote(self, proposal: Proposal, context: Mapping[str, object]) -> Vote:
        missing = [cap for cap in proposal.capabilities if cap not in self.available]
        if missing:
            return Vote(self.name, False, self.weight, f"missing capabilities: {', '.join(sorted(missing))}")
        return Vote(self.name, True, self.weight, "every capability is registered")


class CostMember(ReviewMember):
    """Applies the repository's zero-cost policy to the step's declared tier."""

    name = "cost"
    weight = 2.0

    def __init__(self, policy: ZeroCostPolicy | None = None) -> None:
        self.policy = policy or ZeroCostPolicy()

    def applies_to(self, proposal: Proposal) -> bool:
        return proposal.cost != CostTier.FREE.value

    def vote(self, proposal: Proposal, context: Mapping[str, object]) -> Vote:
        decision = self.policy.check(proposal.as_tool())
        return Vote(self.name, decision.allowed, self.weight, decision.reason)


class PermissionMember(ReviewMember):
    """Applies the executor's permission grant set to the step."""

    name = "permission"
    weight = 2.5

    def __init__(self, policy: PermissionPolicy | None = None) -> None:
        self.policy = policy or PermissionPolicy()

    def applies_to(self, proposal: Proposal) -> bool:
        return bool(proposal.permissions)

    def vote(self, proposal: Proposal, context: Mapping[str, object]) -> Vote:
        decision = self.policy.check(proposal.as_tool())
        return Vote(self.name, decision.allowed, self.weight, decision.reason)


class BlastRadiusMember(ReviewMember):
    """Rejects destructive steps unless the caller approved them explicitly."""

    name = "blast_radius"
    weight = 3.0

    # ``fs.write`` alone is not blast radius here: the workspace jail, the suffix
    # allowlist and the byte cap bound it, and PermissionMember still needs the
    # grant. Anything that reaches outside that box does need explicit approval.
    JAILED = frozenset({"fs.write"})

    def applies_to(self, proposal: Proposal) -> bool:
        return proposal.destructive or bool(proposal.dangerous_permissions - self.JAILED)

    def vote(self, proposal: Proposal, context: Mapping[str, object]) -> Vote:
        if not context.get("approve_dangerous"):
            return Vote(
                self.name,
                False,
                self.weight,
                "destructive step needs approve_dangerous=true",
            )
        budget = int(context.get("write_budget", 0))
        used = int(context.get("writes_used", 0))
        if budget and used >= budget:
            return Vote(self.name, False, self.weight, f"write budget exhausted ({used}/{budget})")
        return Vote(self.name, True, self.weight, "destructive step approved for this run")


class VerificationMember(ReviewMember):
    """Rejects a workspace mutation that declares no verification."""

    name = "verification"
    weight = 1.5

    def __init__(self, verifiers: Iterable[str]) -> None:
        self.verifiers = frozenset(verifiers)

    def applies_to(self, proposal: Proposal) -> bool:
        return proposal.mutates

    def vote(self, proposal: Proposal, context: Mapping[str, object]) -> Vote:
        declared = context.get("verifiers") or ()
        usable = [name for name in declared if name in self.verifiers]
        if not usable:
            return Vote(self.name, False, self.weight, "step writes files but declares no usable verifier")
        return Vote(self.name, True, self.weight, f"verified by {', '.join(sorted(usable))}")


DEFAULT_MEMBERS: tuple[ReviewMember, ...] = (
    CapabilityMember(()),
    CostMember(),
    PermissionMember(),
    BlastRadiusMember(),
    VerificationMember(()),
)


class DynamicCouncil:
    """Assembles a roster per proposal and tallies the votes."""

    def __init__(
        self,
        members: Sequence[ReviewMember] | None = None,
        *,
        quorum: float = 0.5,
        veto_members: Sequence[str] = ("blast_radius", "permission", "capability"),
    ) -> None:
        self.members = list(members if members is not None else DEFAULT_MEMBERS)
        self.quorum = float(quorum)
        self.veto_members = frozenset(veto_members)

    def roster(self, proposal: Proposal) -> list[ReviewMember]:
        return [member for member in self.members if member.applies_to(proposal)]

    def convene(self, proposal: Proposal, context: Mapping[str, object] | None = None) -> CouncilVerdict:
        shared: dict[str, object] = dict(context or {})
        roster = self.roster(proposal)
        if not roster:
            return CouncilVerdict(proposal.step_id, True, True, (), (), ())

        votes = [member.vote(proposal, shared) for member in roster]
        deciding = [vote for vote in votes if vote.approve is not None]
        total_weight = sum(vote.weight for vote in deciding)
        approval_weight = sum(vote.weight for vote in deciding if vote.approve)
        quorum_met = bool(deciding) and approval_weight / total_weight >= self.quorum if total_weight else False

        blockers = [
            f"{vote.member}: {vote.reason}"
            for vote in deciding
            if vote.approve is False and vote.member in self.veto_members
        ]
        rejections = [vote for vote in deciding if vote.approve is False]
        approved = quorum_met and not blockers and not rejections

        return CouncilVerdict(
            step_id=proposal.step_id,
            approved=approved,
            quorum_met=quorum_met,
            members=tuple(member.name for member in roster),
            votes=tuple(votes),
            blockers=tuple(blockers or [f"{vote.member}: {vote.reason}" for vote in rejections]),
        )


def assemble(
    *,
    capabilities: Iterable[str],
    verifiers: Iterable[str],
    allow_paid: bool = False,
    granted_permissions: Iterable[str] | None = None,
    quorum: float = 0.5,
) -> DynamicCouncil:
    """Build the default council from what this process can actually do."""
    permission_policy = PermissionPolicy(set(granted_permissions) if granted_permissions is not None else None)
    return DynamicCouncil(
        [
            CapabilityMember(capabilities),
            CostMember(ZeroCostPolicy(allow_paid=allow_paid)),
            PermissionMember(permission_policy),
            BlastRadiusMember(),
            VerificationMember(verifiers),
        ],
        quorum=quorum,
    )
