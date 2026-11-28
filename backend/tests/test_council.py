"""Dynamic council behaviour: rosters, vetoes, and the reasons they give."""

from __future__ import annotations

import pytest

from jarvis.core.council import (
    BlastRadiusMember,
    CapabilityMember,
    CostMember,
    DynamicCouncil,
    PermissionMember,
    Proposal,
    VerificationMember,
    assemble,
)
from jarvis.tools.policy import PermissionPolicy, ZeroCostPolicy


def _write_proposal(**overrides) -> Proposal:
    base = {
        "step_id": "s1",
        "kind": "workspace.write",
        "description": "write app.py",
        "capabilities": ("fs.write",),
        "permissions": ("fs.write",),
    }
    base.update(overrides)
    return Proposal(**base)


def test_unknown_cost_tier_is_refused():
    with pytest.raises(ValueError):
        Proposal("s1", "k", "d", cost="cheap")


def test_roster_is_assembled_per_proposal():
    council = assemble(
        capabilities=("fs.write", "process.exec"),
        verifiers=("python_syntax",),
        granted_permissions=("fs.write", "process.exec"),
    )
    read_only = Proposal("s1", "memory.recall", "recall", capabilities=("memory.read",))
    shell = Proposal(
        "s2", "shell.run", "run", capabilities=("process.exec",), permissions=("process.exec",)
    )

    # a read-only step declares no permission, so the permission member abstains by absence
    assert [member.name for member in council.roster(read_only)] == ["capability"]
    assert "blast_radius" in [member.name for member in council.roster(shell)]


def test_missing_capability_blocks_the_step():
    council = assemble(capabilities=("fs.read",), verifiers=("python_syntax",))
    verdict = council.convene(_write_proposal(), {"verifiers": ["python_syntax"]})

    assert verdict.approved is False
    assert any("missing capabilities" in blocker for blocker in verdict.blockers)
    assert [vote.member for vote in verdict.votes] == ["capability", "permission", "verification"]


def test_paid_step_is_blocked_until_explicitly_enabled():
    proposal = Proposal("s1", "translate", "paid call", capabilities=(), cost="paid")
    strict = DynamicCouncil([CostMember(ZeroCostPolicy())])
    relaxed = DynamicCouncil([CostMember(ZeroCostPolicy(allow_paid=True))])

    blocked = strict.convene(proposal, {})
    assert blocked.approved is False
    assert "paid" in blocked.blockers[0]

    assert relaxed.convene(proposal, {}).approved is True


def test_ungranted_permission_is_refused():
    council = DynamicCouncil([PermissionMember(PermissionPolicy(set()))])
    verdict = council.convene(_write_proposal(), {})
    assert verdict.approved is False
    assert "missing permissions" in verdict.blockers[0]


def test_jailed_write_needs_no_dangerous_approval():
    council = assemble(
        capabilities=("fs.write",), verifiers=("python_syntax",), granted_permissions=("fs.write",)
    )
    verdict = council.convene(_write_proposal(), {"verifiers": ["python_syntax"]})
    assert verdict.approved is True
    assert "blast_radius" not in verdict.members


def test_process_execution_needs_grant_and_approval():
    council = assemble(
        capabilities=("process.exec",),
        verifiers=(),
        granted_permissions=("process.exec",),
    )
    proposal = Proposal("s1", "shell.run", "run", capabilities=("process.exec",), permissions=("process.exec",))

    denied = council.convene(proposal, {})
    assert denied.approved is False
    assert any("approve_dangerous" in blocker for blocker in denied.blockers)

    allowed = council.convene(proposal, {"approve_dangerous": True})
    assert allowed.approved is True


def test_write_without_a_declared_verifier_is_refused():
    council = DynamicCouncil([VerificationMember(("python_syntax",))])
    verdict = council.convene(_write_proposal(), {})
    assert verdict.approved is False
    assert "no usable verifier" in verdict.blockers[0]

    unknown = DynamicCouncil([VerificationMember(("python_syntax",))])
    assert unknown.convene(_write_proposal(), {"verifiers": ["imaginary"]}).approved is False


def test_write_budget_stops_the_nth_write():
    member = BlastRadiusMember()
    proposal = Proposal(
        "s1", "shell.run", "run", permissions=("process.exec",), destructive=True
    )
    assert member.vote(proposal, {"approve_dangerous": True, "write_budget": 2, "writes_used": 1}).approve is True
    exhausted = member.vote(proposal, {"approve_dangerous": True, "write_budget": 2, "writes_used": 2})
    assert exhausted.approve is False
    assert "budget" in exhausted.reason


def test_empty_roster_approves_without_inventing_votes():
    # CostMember only applies to non-free work, so a free step has an empty roster.
    council = DynamicCouncil([CostMember()])
    verdict = council.convene(Proposal("s1", "k", "d", cost="free"), {})
    assert verdict.approved is True
    assert verdict.votes == ()
    assert verdict.members == ()


def test_verdict_serialises_with_reasons():
    council = assemble(capabilities=(), verifiers=(), granted_permissions=())
    verdict = council.convene(_write_proposal(), {})
    payload = verdict.to_dict()

    assert payload["step_id"] == "s1"
    assert payload["approved"] is False
    assert payload["votes"][0]["reason"]
    assert set(payload) == {"step_id", "approved", "quorum_met", "members", "votes", "blockers"}
