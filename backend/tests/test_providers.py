"""Provider registry: cost policy, configuration truth, URL building, usage."""

from __future__ import annotations

import pytest

from jarvis.providers.catalog import FreeApi
from jarvis.providers.registry import ProviderError, ProviderRegistry, Usage
from jarvis.tools.registry import UnifiedToolRegistry
from jarvis.tools.schema import CostTier


def test_paid_providers_are_excluded_by_default():
    registry = ProviderRegistry()
    chain = registry.fallback_chain()
    assert "anthropic" not in chain and "openai" not in chain
    assert all(registry.model_providers[name].cost is not CostTier.PAID for name in chain)


def test_paid_providers_appear_when_explicitly_allowed(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    registry = ProviderRegistry()
    assert "anthropic" in registry.fallback_chain(allow_paid=True)
    assert "anthropic" not in registry.fallback_chain()


def test_configuration_is_reported_from_the_environment(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    registry = ProviderRegistry()
    ok, why = registry.configured("gemini")
    assert ok is False and "GEMINI_API_KEY" in why

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    assert registry.configured("gemini")[0] is True
    assert registry.configured("ollama")[0] is True  # local, no key needed


def test_unknown_provider_is_an_error_not_a_guess():
    registry = ProviderRegistry()
    with pytest.raises(ProviderError):
        registry.resolve("does-not-exist")
    with pytest.raises(ProviderError):
        registry.resolve("ollama", "no-such-model")


def test_url_building_requires_every_declared_parameter():
    registry = ProviderRegistry()
    url = registry.build_url("frankfurter", {"from": "USD", "to": "EUR"})
    assert url == "https://api.frankfurter.app/latest?from=USD&to=EUR"
    with pytest.raises(ProviderError):
        registry.build_url("frankfurter", {"from": "USD"})


def test_search_apis_finds_weather_by_tag():
    registry = ProviderRegistry()
    names = [api.name for api in registry.search_apis("weather")]
    assert names == ["open-meteo"]


def test_free_apis_join_the_unified_registry_once():
    registry = ProviderRegistry()
    tools = UnifiedToolRegistry()
    first = registry.register_into(tools)
    size_after_first = len(tools.all())
    second = registry.register_into(tools)
    assert len(first) == len(registry.apis)
    assert len(second) == len(first)
    assert len(tools.all()) == size_after_first, "re-registering must not duplicate tools"
    weather = tools.get("api:open-meteo")
    assert weather is not None
    assert weather.cost.tier is CostTier.FREE
    assert "network.read" in weather.permissions


def test_a_failed_call_is_recorded_rather_than_hidden(monkeypatch):
    registry = ProviderRegistry()
    registry.apis["dead"] = FreeApi(
        name="dead",
        title="Dead endpoint",
        description="connection refused on purpose",
        url_template="http://127.0.0.1:9/nothing/{query}",
        params={"query": "str"},
    )
    result = registry.call("dead", {"query": "x"}, timeout_s=1.0)
    assert result["ok"] is False
    usage = registry.usage_report()["dead"]
    assert usage["calls"] == 1 and usage["failures"] == 1
    assert usage["last_error"]


def test_usage_aggregates_latency():
    usage = Usage()
    usage.record(True, 0.2)
    usage.record(True, 0.4)
    usage.record(False, 0.0, "boom")
    assert usage.to_dict() == {"calls": 3, "failures": 1, "mean_latency_s": 0.2, "last_error": "boom"}
