import json
import sys

import pytest

from jarvis.tools.cli_anything import CliAnythingGenerator, CliHubAdapter
from jarvis.tools.executor import SandboxedExecutor
from jarvis.tools.registry import UnifiedToolRegistry

HUB = '''#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if not args:
    sys.exit(1)
cmd = args[0]
if cmd == "search":
    print(json.dumps({"tools": [
        {"name": "fakecli", "description": "A fake CLI tool for tests", "license": "MIT", "tags": ["test", "cli"]}
    ]}))
elif cmd == "inspect":
    name = args[1]
    license_name = "Proprietary" if name == "paidtool" else "MIT"
    print(json.dumps({"name": name, "license": license_name, "dependencies": ["python"]}))
elif cmd == "install":
    print(json.dumps({"installed": args[1]}))
elif cmd == "validate":
    print(json.dumps({"name": args[1], "valid": True}))
elif cmd == "list":
    print(json.dumps({"tools": [{"name": "fakecli"}]}))
else:
    print(json.dumps({"error": "unknown"}))
    sys.exit(2)
'''

FAKE_CLI = '''#!/usr/bin/env python3
import sys
print("fakecli ok " + " ".join(sys.argv[1:]))
'''


@pytest.fixture()
def bin_dir(tmp_path, monkeypatch):
    b = tmp_path / "bin"
    b.mkdir()
    for name, body in (("cli-hub", HUB), ("fakecli", FAKE_CLI)):
        path = b / name
        path.write_text(body)
        path.chmod(0o755)
    monkeypatch.setenv("PATH", f"{b}:/usr/local/bin:/usr/bin:/bin")
    return b


def adapter(tmp_path):
    executor = SandboxedExecutor(tmp_path / "work", {}, audit_path=tmp_path / "audit.jsonl", approver=lambda p, a: True)
    return CliHubAdapter(executor, command=["cli-hub"])


def test_unavailable_hub_reports_clearly(tmp_path):
    executor = SandboxedExecutor(tmp_path / "work", {}, approver=lambda p, a: True)
    hub = CliHubAdapter(executor, command=["definitely-not-a-real-cli-hub"])
    ok, why = hub.available()
    assert ok is False
    assert "not installed" in why
    assert hub.search("anything")[0] is False


def test_search_and_register_into_registry(tmp_path, bin_dir):
    hub = adapter(tmp_path)
    assert hub.available()[0]
    ok, payload = hub.search("fake")
    assert ok and payload["tools"][0]["name"] == "fakecli"
    registry = UnifiedToolRegistry()
    results = hub.register_into(registry, "fake")
    assert results and results[0].status == "registered"
    tool = registry.get("cli-anything:fakecli")
    assert tool is not None
    assert "process.exec" in tool.permissions
    assert tool.dangerous is True


def test_execute_registered_tool(tmp_path, bin_dir):
    hub = adapter(tmp_path)
    registry = UnifiedToolRegistry()
    hub.register_into(registry, "fake")
    result = hub.execute("fakecli", ["--version"])
    assert result.ok
    assert "fakecli ok --version" in result.stdout


def test_execute_unregistered_tool_is_refused(tmp_path, bin_dir):
    hub = adapter(tmp_path)
    result = hub.execute("fakecli", ["--version"])
    assert result.ok is False
    assert "not a registered" in result.error


def test_install_refuses_unapproved_license(tmp_path, bin_dir):
    hub = adapter(tmp_path)
    ok, why = hub.install("paidtool")
    assert ok is False
    assert "license" in why


def test_install_accepts_mit(tmp_path, bin_dir):
    hub = adapter(tmp_path)
    ok, payload = hub.install("fakecli")
    assert ok and payload["installed"] == "fakecli"


def test_invalid_tool_name_is_rejected(tmp_path, bin_dir):
    hub = adapter(tmp_path)
    ok, why = hub.install("../../etc/passwd")
    assert ok is False


def test_generator_requires_installation(tmp_path):
    executor = SandboxedExecutor(tmp_path / "work", {}, approver=lambda p, a: True)
    gen = CliAnythingGenerator(executor, command=["not-a-real-generator"])
    assert gen.available()[0] is False
    assert gen.generate("gimp").ok is False
