import pytest

from jarvis.tools.builtin import register_builtins
from jarvis.tools.policy import PermissionPolicy, ZeroCostPolicy
from jarvis.tools.registry import UnifiedToolRegistry
from jarvis.tools.schema import CostInfo, CostTier, ToolDescriptor, ToolResult, Trust


def make(name="search_web", provider="browser", **kwargs):
    return ToolDescriptor(
        provider=provider,
        name=name,
        description=kwargs.pop("description", "Search the web for pages"),
        tags=kwargs.pop("tags", ("web", "search")),
        **kwargs,
    )


def test_duplicate_schema_is_not_registered_twice():
    registry = UnifiedToolRegistry()
    first = registry.register(make())
    second = registry.register(make(provider="other-provider"))
    assert first.status == "registered"
    assert second.status == "duplicate"
    assert len(registry.all()) == 1


def test_higher_trust_replaces_duplicate():
    registry = UnifiedToolRegistry()
    registry.register(make(trust=Trust.UNVERIFIED))
    result = registry.register(make(provider="verified-source", trust=Trust.VERIFIED))
    assert result.status == "replaced"
    assert registry.all()[0].trust is Trust.VERIFIED


def test_search_ranks_relevant_tool_first():
    registry = UnifiedToolRegistry()
    register_builtins(registry)
    results = registry.search("search the web for research")
    assert results
    assert results[0]["name"] in {"search_web", "open_page", "compare_sources"}


def test_index_excludes_paid_tools_by_default():
    registry = UnifiedToolRegistry()
    register_builtins(registry)
    keys = {t["key"] for t in registry.index()}
    assert "premium-tts:cloud_voice" not in keys


def test_paid_tool_is_blocked_by_cost_policy():
    registry = UnifiedToolRegistry()
    register_builtins(registry)
    decision = registry.check("premium-tts:cloud_voice")
    assert decision.allowed is False
    assert "paid" in decision.reason


def test_cost_policy_can_be_opened_explicitly():
    registry = UnifiedToolRegistry(cost_policy=ZeroCostPolicy(allow_paid=True))
    register_builtins(registry)
    assert registry.check("premium-tts:cloud_voice").allowed is True


def test_permission_policy_blocks_missing_permissions():
    registry = UnifiedToolRegistry(permission_policy=PermissionPolicy(granted={"fs.read"}))
    registry.register(make(name="write_file", provider="files", permissions=("fs.write",)))
    decision = registry.check("files:write_file")
    assert decision.allowed is False
    assert "fs.write" in decision.reason


def test_untrusted_tool_is_refused():
    registry = UnifiedToolRegistry()
    registry.register(make(trust=Trust.UNTRUSTED))
    assert registry.check("browser:search_web").allowed is False


def test_dangerous_tool_is_flagged():
    registry = UnifiedToolRegistry()
    registry.register(make(name="device_action", provider="android", permissions=("device.control",)))
    assert registry.get("android:device_action").dangerous is True


def test_analytics_track_failures():
    registry = UnifiedToolRegistry()
    registry.register(make())
    registry.record_call("browser:search_web", ToolResult(ok=False, error="boom", duration_s=0.2))
    analytics = registry.analytics()["browser:search_web"]
    assert analytics["calls"] == 1
    assert analytics["failures"] == 1
    assert analytics["reliability"] < 1.0


def test_memory_handlers_execute_through_registry():
    from jarvis.memory.store import MemoryStore

    registry = UnifiedToolRegistry()
    memory = MemoryStore(":memory:")
    register_builtins(registry, memory)
    remember = registry.get("memory:remember")
    result = remember.handler(text="the user likes Arabic", tags=["user"])
    assert result["id"] == 1
    recall = registry.get("memory:recall")
    found = recall.handler(query="Arabic")
    assert found and found[0]["text"] == "the user likes Arabic"
