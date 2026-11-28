import json
import sys

from jarvis.tools.executor import CommandPolicy, SandboxedExecutor


def executor(tmp_path, **policy_kwargs):
    policy = CommandPolicy(name="python", binary=sys.executable, **policy_kwargs)
    return SandboxedExecutor(tmp_path, {"python": policy}, audit_path=tmp_path / "audit.jsonl")


def test_allowed_command_runs(tmp_path):
    ex = executor(tmp_path)
    result = ex.run("python", ["-c", "print('hello')"])
    assert result.ok
    assert result.stdout.strip() == "hello"
    assert result.code == 0


def test_unknown_policy_is_refused(tmp_path):
    result = executor(tmp_path).run("nope", ["-c", "print(1)"])
    assert not result.ok
    assert "no policy" in result.error


def test_subcommand_allowlist_blocks_others(tmp_path):
    ex = executor(tmp_path, allowed_subcommands=frozenset({"safe"}))
    assert ex.run("python", ["evil"]).ok is False
    assert "not allowed" in ex.run("python", ["evil"]).error


def test_path_escape_is_blocked(tmp_path):
    ex = executor(tmp_path)
    result = ex.run("python", ["/etc/passwd"])
    assert not result.ok
    assert "escapes the workspace" in result.error


def test_timeout_kills_the_process(tmp_path):
    ex = executor(tmp_path, timeout_s=0.6)
    result = ex.run("python", ["-c", "import time; time.sleep(10)"])
    assert not result.ok
    assert "timed out" in result.error


def test_output_is_truncated(tmp_path):
    ex = executor(tmp_path, max_output_bytes=32)
    result = ex.run("python", ["-c", "print('x' * 500)"])
    assert result.ok
    assert result.truncated is True
    assert len(result.stdout) <= 32


def test_secrets_are_not_passed_through(tmp_path):
    ex = executor(tmp_path)
    result = ex.run(
        "python",
        ["-c", "import os; print(os.environ.get('MY_SECRET_TOKEN', 'missing'))"],
        env={"MY_SECRET_TOKEN": "s3cr3t"},
    )
    assert result.ok
    assert result.stdout.strip() == "missing"


def test_env_allowlist_passes_named_variables(tmp_path):
    ex = executor(tmp_path, env_allow=("SAFE_FLAG",))
    result = ex.run("python", ["-c", "import os; print(os.environ.get('SAFE_FLAG', 'missing'))"], env={"SAFE_FLAG": "on"})
    assert result.stdout.strip() == "on"


def test_approval_is_required_when_configured(tmp_path):
    policy = CommandPolicy(name="python", binary=sys.executable, requires_approval=True)
    denied = SandboxedExecutor(tmp_path, {"python": policy})
    assert denied.run("python", ["-c", "print(1)"]).ok is False
    allowed = SandboxedExecutor(tmp_path, {"python": policy}, approver=lambda p, a: True)
    assert allowed.run("python", ["-c", "print(1)"]).ok is True


def test_audit_log_records_every_attempt(tmp_path):
    ex = executor(tmp_path)
    ex.run("python", ["-c", "print(1)"])
    ex.run("python", ["/etc/passwd"])
    lines = (tmp_path / "audit.jsonl").read_text().strip().splitlines()
    assert len(lines) == 2
    records = [json.loads(line) for line in lines]
    assert any("blocked" in r for r in records)
    assert any(r.get("ok") is True for r in records)


def test_working_directory_is_jailed(tmp_path):
    ex = executor(tmp_path)
    result = ex.run("python", ["-c", "print(1)"], cwd="../../")
    assert not result.ok
    assert "escapes" in result.error


def test_audit_never_records_a_credential(tmp_path):
    ex = executor(tmp_path)
    secret = "sk-live-abcdefghijklmnopqrstuvwx"
    result = ex.run("python", ["-c", "print(1)", "--api-key", secret])
    assert result.ok
    written = (tmp_path / "audit.jsonl").read_text()
    assert secret not in written
    assert "<redacted>" in written


def test_redaction_leaves_ordinary_arguments_alone():
    from jarvis.tools.executor import redact_argv, redact

    assert redact_argv(["list", "--limit", "5", "README.md"]) == ["list", "--limit", "5", "README.md"]
    assert redact("nothing secret here") == "nothing secret here"
    assert redact_argv(["tool", "--password", "hunter2"]) == ["tool", "--password", "<redacted>"]
    assert "ghp_" not in redact("token ghp_abcdefghijklmnopqrstuvwxyz0123456789")
