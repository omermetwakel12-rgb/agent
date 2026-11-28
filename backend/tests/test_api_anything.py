import sys

import pytest

from jarvis.tools.api_anything import ApiAnythingAdapter, ApiAnythingUnavailable
from jarvis.tools.mcp import McpError
from jarvis.tools.registry import UnifiedToolRegistry

FAKE_SERVER = '''#!/usr/bin/env python3
import json, sys

TOOLS = [
    {"name": "list_sites", "description": "List supported sites", "inputSchema": {"type": "object"}},
    {"name": "search_operations", "description": "Search operations", "inputSchema": {"type": "object"}},
    {"name": "list_operations", "description": "List operations for a site", "inputSchema": {"type": "object"}},
    {"name": "call_operation", "description": "Call an operation", "inputSchema": {"type": "object"}},
]

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    if "id" not in msg:
        continue
    method = msg.get("method")
    params = msg.get("params") or {}
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05", "serverInfo": {"name": "fake-api-anything"}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "list_sites":
            payload = {"sites": ["example.com"]}
        elif name == "search_operations":
            payload = {"operations": [
                {"id": "example.search", "description": "Search example.com",
                 "input_schema": {"type": "object", "properties": {"q": {"type": "string"}}},
                 "permissions": ["network.read"], "tags": ["web", "search"]}
            ]}
        elif name == "list_operations":
            payload = {"operations": [
                {"id": "example.search", "description": "Search example.com", "auth": "site_session"}
            ]}
        elif name == "call_operation":
            payload = {"ok": True, "echo": args}
        else:
            payload = {"error": "unknown tool"}
        result = {"content": [{"type": "text", "text": json.dumps(payload)}]}
    else:
        result = {}
    send({"jsonrpc": "2.0", "id": msg["id"], "result": result})
'''


@pytest.fixture()
def server_cmd(tmp_path):
    path = tmp_path / "fake_api_anything.py"
    path.write_text(FAKE_SERVER)
    return [sys.executable, str(path)]


def test_unconfigured_adapter_reports_clearly(monkeypatch):
    monkeypatch.delenv("JARVIS_API_ANYTHING_CMD", raising=False)
    monkeypatch.delenv("JARVIS_API_ANYTHING_URL", raising=False)
    adapter = ApiAnythingAdapter(command=None, http_url=None)
    ok, why = adapter.available()
    assert ok is False
    assert "not configured" in why
    with pytest.raises(ApiAnythingUnavailable):
        with adapter._session():
            pass


def test_list_and_search_over_mcp(server_cmd):
    adapter = ApiAnythingAdapter(command=server_cmd)
    assert adapter.available()[0] is True
    assert adapter.list_sites()["sites"] == ["example.com"]
    ops = adapter.search_operations("search")["operations"]
    assert ops[0]["id"] == "example.search"


def test_call_returns_payload(server_cmd):
    adapter = ApiAnythingAdapter(command=server_cmd)
    result = adapter.call("example.search", {"q": "jarvis"})
    assert result["ok"] is True
    assert result["echo"]["params"]["q"] == "jarvis"


def test_missing_server_tool_fails_loudly(server_cmd):
    adapter = ApiAnythingAdapter(command=server_cmd)
    adapter.tool_map["list_sites"] = "renamed_tool"
    with pytest.raises(McpError):
        adapter.list_sites()


def test_operations_register_as_declared_not_trusted(server_cmd):
    adapter = ApiAnythingAdapter(command=server_cmd)
    registry = UnifiedToolRegistry()
    results = adapter.register_into(registry, site="example.com")
    assert results and results[0].status == "registered"
    tool = registry.get("api-anything:example.search")
    assert tool is not None
    assert tool.trust.value == "declared"
    assert tool.cost.tier.value == "free"
    assert tool.auth == "site_session"


def test_registry_search_finds_api_anything_operation(server_cmd):
    adapter = ApiAnythingAdapter(command=server_cmd)
    registry = UnifiedToolRegistry()
    adapter.register_into(registry, site="example.com")
    found = registry.search("search example.com web")
    assert found[0]["key"] == "api-anything:example.search"
