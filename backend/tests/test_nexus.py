"""Nexus engine behaviour: planning, jailing, execution, verification, honesty."""

from __future__ import annotations

import json
import textwrap
from pathlib import Path

import pytest

from jarvis.core.graph import Graph
from jarvis.core.nexus import Limits, NexusCore, Workspace, detect_locale
from jarvis.core.verification import run_checks
from jarvis.storage.persistent_memory import PersistentMemory
from jarvis.tools.builtin import register_builtins
from jarvis.tools.registry import UnifiedToolRegistry


def build_core(tmp_path: Path, **overrides) -> NexusCore:
    memory = PersistentMemory(tmp_path / "data" / "persistent-memory.json")
    registry = UnifiedToolRegistry()
    register_builtins(registry, memory)
    params = {
        "memory": memory,
        "workspace": tmp_path / "workspace",
        "graph": Graph(),
        "tools": registry,
    }
    params.update(overrides)
    return NexusCore(**params)


def test_detect_locale_separates_arabic_and_english():
    assert detect_locale("أنشئ لي مشروعاً") == "ar"
    assert detect_locale("create a project for me") == "en"
    assert detect_locale("1234 !!!") == "en"
    # balanced code-switching leans Arabic, which is the safer default for a reply
    assert detect_locale("build واجهة") == "ar"
    assert detect_locale("build the واجهة now please") == "en"


def test_plan_is_deterministic_and_bounded(tmp_path):
    core = build_core(tmp_path)
    first = core.plan("أنشئ مشروعاً صغيراً")
    second = core.plan("أنشئ مشروعاً صغيراً")

    assert first.intent == "scaffold"
    assert first.locale == "ar"
    assert first.to_dict() == second.to_dict()
    assert "workspace.write" in [step.kind for step in first.steps]

    capped = core.plan("create a project", max_steps=2)
    assert len(capped.steps) <= 2
    assert capped.truncated >= 1


def test_empty_and_oversized_instructions_are_refused(tmp_path):
    core = build_core(tmp_path)
    with pytest.raises(ValueError):
        core.plan("   ")
    with pytest.raises(ValueError):
        core.plan("x" * 2001)
    with pytest.raises(ValueError):
        core.plan("hello", locale="fr")


def test_scaffold_run_writes_and_verifies_files(tmp_path):
    core = build_core(tmp_path)
    result = core.run("أنشئ لي مشروعاً أولياً بواجهة احترافية").to_dict()

    assert result["status"] == "completed"
    assert result["intent"] == "scaffold"
    assert result["locale"] == "ar"
    assert result["verification"]["status"] == "passed"
    assert result["verification"]["passed"] is True
    assert set(result["artifacts"]) == {"README.md", "app.py", "pyproject.toml", "tests/test_app.py"}
    assert "verifying" in result["state_trail"]
    assert result["state"] == "completed"
    assert "أنجزت المهمة" in result["answer"]

    for artifact in result["artifacts"]:
        assert (tmp_path / "workspace" / artifact).is_file()
    # the generated app really compiles under this interpreter
    compile((tmp_path / "workspace" / "app.py").read_text(encoding="utf-8"), "app.py", "exec")


def test_generated_scaffold_actually_serves(tmp_path):
    core = build_core(tmp_path)
    core.run("create a small project")
    server_code = (tmp_path / "workspace" / "app.py").read_text(encoding="utf-8")
    namespace: dict = {"__name__": "generated_app"}
    exec(compile(server_code, "app.py", "exec"), namespace)  # noqa: S102 - we generated it

    server = namespace["make_server"](0)
    assert server.server_address[1] > 0
    server.server_close()


def test_state_trail_follows_the_operational_machine(tmp_path):
    core = build_core(tmp_path)
    trail = core.run("create a project").to_dict()["state_trail"]
    assert trail[:4] == ["thinking", "planning", "executing", "verifying"]
    assert trail[-1] == "completed"
    assert core.state.state.value == "completed"


def test_research_intent_enters_the_research_state(tmp_path):
    core = build_core(tmp_path)
    result = core.run("research open source speech engines and compare them").to_dict()
    assert "researching" in result["state_trail"]
    assert result["status"] == "completed"
    assert result["verification"]["status"] == "inconclusive"
    # no artifacts means no pass claim
    assert "was checked" not in result["answer"]
    assert "inconclusive" in result["answer"].lower()


def test_memory_survives_a_new_core_instance(tmp_path):
    first = build_core(tmp_path)
    stored = first.run("remember that the free tier expires in March").to_dict()
    assert stored["status"] == "completed"
    assert stored["intent"] == "remember"
    assert (tmp_path / "data" / "persistent-memory.json").is_file()

    second = build_core(tmp_path)
    recalled = second.run("memory: what do you know about free tier").to_dict()
    texts = [hit["text"] for hit in recalled["memory_hits"]]
    assert any("March" in text for text in texts)
    assert "Recalled 1" in recalled["answer"]


def test_ungranted_write_is_blocked_and_nothing_is_written(tmp_path):
    core = build_core(tmp_path, granted_permissions=("fs.read",))
    result = core.run("create a project").to_dict()

    assert result["status"] == "blocked"
    assert all(step["status"] == "blocked" for step in result["steps"] if step["kind"] == "workspace.write")
    assert any("missing permissions" in blocker for council in result["councils"] for blocker in council["blockers"])
    assert result["artifacts"] == []
    assert not (tmp_path / "workspace" / "app.py").exists()
    assert result["state"] == "error"


def test_write_without_verifiers_is_blocked_by_the_verification_member(tmp_path, monkeypatch):
    from jarvis.core.nexus import PlannedStep

    unverifiable = PlannedStep(
        kind="workspace.write",
        description="write without a check",
        args={"path": "app.py", "content": "x = 1\n"},
        capabilities=("fs.write",),
        permissions=("fs.write",),
    )
    monkeypatch.setattr(NexusCore, "_scaffold_steps", lambda self, text: [unverifiable])
    core = build_core(tmp_path)
    result = core.run("create a project").to_dict()

    assert result["status"] == "blocked"
    assert any("no usable verifier" in blocker for blocker in result["councils"][0]["blockers"])
    assert not (tmp_path / "workspace" / "app.py").exists()


def test_failed_verification_marks_the_run_failed(tmp_path, monkeypatch):
    broken = {"app.py": "def broken(:\n"}
    monkeypatch.setattr(NexusCore, "_scaffold_files", staticmethod(lambda slug, text: broken))
    core = build_core(tmp_path)
    result = core.run("create a project").to_dict()

    assert result["status"] == "failed"
    assert result["verification"]["status"] == "failed"
    failed_checks = [check for check in result["verification"]["checks"] if not check["ok"]]
    assert failed_checks and failed_checks[0]["name"] == "python_syntax"
    assert failed_checks[0]["line"] == 1
    assert result["state"] == "error"
    assert "stopped because an essential step failed" in result["answer"]
    assert "Verification: failed" in result["answer"]


def test_workspace_jail_refuses_escapes_and_odd_suffixes(tmp_path):
    workspace = Workspace(tmp_path / "jail")
    with pytest.raises(ValueError):
        workspace.write("../escape.py", "x = 1\n")
    with pytest.raises(ValueError):
        workspace.write("/etc/passwd", "x = 1\n")
    with pytest.raises(ValueError):
        workspace.write("script.sh", "echo hi\n")
    with pytest.raises(ValueError):
        workspace.write("big.py", "x" * (workspace.limits.max_write_bytes + 1))
    assert workspace.write("nested/ok.py", "x = 1\n").is_file()


def test_inspect_indexes_the_configured_root_and_ranks_nodes(tmp_path):
    source = tmp_path / "src" / "pkg"
    source.mkdir(parents=True)
    (source / "__init__.py").write_text("")
    (source / "core.py").write_text(
        textwrap.dedent(
            '''
            def decay(value, factor):
                return value * factor


            def rank(origin):
                return decay(origin, 0.618)
            '''
        )
    )
    core = build_core(tmp_path, index_root=tmp_path / "src")
    result = core.run("where is the decay function").to_dict()

    assert result["intent"] == "inspect"
    assert result["graph"]["origin"].endswith("decay")
    assert result["graph"]["results"]
    assert len(core.graph) > 0


def test_limits_are_enforced_on_memory_and_steps(tmp_path):
    core = build_core(tmp_path, limits=Limits(max_steps=1, memory_limit=1))
    result = core.run("create a project").to_dict()
    assert len(result["plan"]["steps"]) == 1
    assert result["plan"]["truncated"] > 0
    assert any("truncated" in warning for warning in result["warnings"])
    # the surviving step is the memory recall, so the run can legitimately complete
    assert [step["kind"] for step in result["steps"]] == ["memory.recall"]
    assert result["status"] == "completed"
    assert result["artifacts"] == []


def test_failures_are_reported_not_raised(tmp_path):
    core = build_core(tmp_path, granted_permissions=("fs.write",))
    core._handlers["memory.remember"] = lambda step, context: (_ for _ in ()).throw(RuntimeError("disk on fire"))
    result = core.run("remember that the sky is green").to_dict()

    assert result["status"] in {"failed", "partial"}
    failing = [step for step in result["steps"] if step["status"] == "failed"]
    assert failing and "disk on fire" in failing[0]["summary"]


def test_describe_exposes_only_real_capabilities(tmp_path):
    core = build_core(tmp_path)
    described = core.describe()
    assert "fs.write" in described["capabilities"]
    assert described["planner"] == "deterministic"
    assert described["step_kinds"]
    assert set(described["limits"]) == {
        "max_steps",
        "max_write_bytes",
        "max_files_per_run",
        "max_instruction_chars",
    }


def test_verification_report_distinguishes_inconclusive_from_passed(tmp_path):
    empty = run_checks(("python_syntax",), [])
    assert empty.status == "inconclusive"
    assert empty.passed is False

    good = tmp_path / "good.py"
    good.write_text("x = 1\n")
    passed = run_checks(("python_syntax", "non_empty"), [good])
    assert passed.status == "passed"

    unknown = run_checks(("nope",), [good])
    assert unknown.status == "inconclusive"
    assert unknown.checks[0].ok is False


def test_json_artifacts_are_validated(tmp_path):
    artifact = tmp_path / "config.json"
    artifact.write_text(json.dumps({"ok": True}))
    assert run_checks(("json_parse",), [artifact]).status == "passed"
    artifact.write_text("{not json")
    broken = run_checks(("json_parse",), [artifact])
    assert broken.status == "failed"
    assert broken.checks[0].line == 1
