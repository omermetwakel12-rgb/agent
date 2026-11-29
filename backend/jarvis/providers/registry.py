"""Provider registry: what is configured, what is free, what was used.

The registry never assumes that a provider works because it is listed. Model
providers are only "configured" when their key environment variable exists (or
they need no key at all), and API providers are validated by calling them.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from ..tools.schema import CostInfo, CostTier, ToolDescriptor, Trust
from .catalog import FREE_APIS, MODELS, MODEL_PROVIDERS, FreeApi, ModelSpec, ProviderSpec

USER_AGENT = "JARVIS/0.1 (+https://github.com/omermetwakel12-rgb/agent)"
MAX_BYTES = 256 * 1024


class ProviderError(RuntimeError):
    pass


@dataclass
class Usage:
    calls: int = 0
    failures: int = 0
    total_latency_s: float = 0.0
    last_error: str = ""

    def record(self, ok: bool, latency_s: float, error: str = "") -> None:
        self.calls += 1
        self.total_latency_s += latency_s
        if not ok:
            self.failures += 1
            self.last_error = error

    def to_dict(self) -> dict:
        return {
            "calls": self.calls,
            "failures": self.failures,
            "mean_latency_s": round(self.total_latency_s / self.calls, 3) if self.calls else None,
            "last_error": self.last_error,
        }


@dataclass
class ProviderRegistry:
    model_providers: dict[str, ProviderSpec] = field(default_factory=lambda: dict(MODEL_PROVIDERS))
    apis: dict[str, FreeApi] = field(default_factory=lambda: dict(FREE_APIS))
    models: tuple[ModelSpec, ...] = MODELS
    usage: dict[str, Usage] = field(default_factory=dict)

    # -- model providers ---------------------------------------------------

    def configured(self, name: str) -> tuple[bool, str]:
        spec = self.model_providers.get(name)
        if spec is None:
            return False, f"unknown provider '{name}'"
        if not spec.key_env:
            return True, "no key required (local or self-hosted)"
        if os.environ.get(spec.key_env):
            return True, f"{spec.key_env} is set"
        return False, f"{spec.key_env} is not set"

    def models_for(self, provider: str, *, free_only: bool = False) -> list[ModelSpec]:
        return [
            m
            for m in self.models
            if m.provider == provider and (not free_only or m.cost is CostTier.FREE)
        ]

    def fallback_chain(self, *, allow_paid: bool = False) -> list[str]:
        """Providers to try, cheapest first. Paid ones only when asked for."""
        tiers = {CostTier.FREE: 0, CostTier.FREE_QUOTA: 1, CostTier.PAID: 2}
        usable: list[tuple[int, str]] = []
        for name, spec in self.model_providers.items():
            if spec.cost is CostTier.PAID and not allow_paid:
                continue
            ok, _ = self.configured(name)
            if ok:
                usable.append((tiers[spec.cost], name))
        return [name for _, name in sorted(usable)]

    def resolve(self, provider: str, model_id: str | None = None) -> ModelSpec:
        """Pick a concrete model. Paid models need an explicit provider choice."""
        if provider not in self.model_providers:
            raise ProviderError(f"unknown provider '{provider}'")
        candidates = self.models_for(provider)
        if not candidates:
            raise ProviderError(f"no models registered for '{provider}'")
        if model_id is None:
            return candidates[0]
        for model in candidates:
            if model.id == model_id:
                return model
        raise ProviderError(f"unknown model '{model_id}' for '{provider}': {[c.id for c in candidates]}")

    # -- free APIs ---------------------------------------------------------

    def api_names(self) -> list[str]:
        return sorted(self.apis)

    def search_apis(self, query: str) -> list[FreeApi]:
        needle = query.lower().strip()
        if not needle:
            return [self.apis[n] for n in self.api_names()]
        hits = []
        for api in self.apis.values():
            haystack = " ".join((api.name, api.title, api.description, *api.tags)).lower()
            if needle in haystack:
                hits.append(api)
        return hits

    def build_url(self, name: str, params: dict | None = None) -> str:
        api = self.apis.get(name)
        if api is None:
            raise ProviderError(f"unknown api '{name}'; known: {self.api_names()}")
        values = {k: urllib.parse.quote(str(v), safe="") for k, v in (params or {}).items()}
        missing = [k for k in api.params if k not in values]
        if missing:
            raise ProviderError(f"{name} needs {missing}")
        try:
            return api.url_template.format(**values)
        except KeyError as exc:
            raise ProviderError(f"{name} has an unknown placeholder {exc}") from exc

    def call(self, name: str, params: dict | None = None, *, timeout_s: float = 15.0) -> dict:
        """Call a free API. Returns ``{ok, status, latency_s, body, url}``."""
        api = self.apis[name]
        url = self.build_url(name, params)
        headers = {"User-Agent": USER_AGENT}
        if api.key_env and os.environ.get(api.key_env):
            headers["Authorization"] = f"Bearer {os.environ[api.key_env]}"
        started = time.perf_counter()
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout_s) as response:
                body = response.read(MAX_BYTES).decode("utf-8", "replace")
                status = response.status
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            latency = time.perf_counter() - started
            self._usage(name).record(False, latency, str(exc)[:200])
            return {"ok": False, "status": 0, "latency_s": round(latency, 3), "error": str(exc)[:200], "url": url}
        latency = time.perf_counter() - started
        parsed: object = body
        content_type = ""
        try:
            parsed = json.loads(body)
        except ValueError:
            content_type = "text"
        self._usage(name).record(True, latency)
        return {
            "ok": True,
            "status": status,
            "latency_s": round(latency, 3),
            "content_type": content_type or "json",
            "body": parsed,
            "url": url,
        }

    def validate(self, name: str) -> dict:
        """A real call with harmless parameters, used when the user asks for proof."""
        probes = {
            "open-meteo": {"latitude": 24.71, "longitude": 46.68},
            "frankfurter": {"from": "USD", "to": "EUR"},
            "wikipedia": {"lang": "en", "title": "Jarvis"},
            "hackernews": {"query": "python"},
            "arxiv": {"query": "speech synthesis"},
            "github": {"query": "piper tts"},
        }
        if name not in probes:
            return {"ok": False, "error": f"no validation probe for {name}"}
        return self.call(name, probes[name])

    # -- tool registry bridge ---------------------------------------------

    def register_into(self, registry) -> list:
        """Register every free API as a callable tool in the unified registry."""
        results = []
        for api in self.apis.values():
            descriptor = ToolDescriptor(
                provider="api",
                name=api.name,
                description=api.description,
                input_schema={"type": "object", "properties": {k: {"type": v} for k, v in api.params.items()}},
                output_schema={"type": "object", "properties": {"ok": {"type": "boolean"}, "body": {}}},
                auth=api.auth,
                permissions=("network.read",),
                cost=CostInfo(CostTier.FREE, api.rate_limit or None, "public endpoint, no key needed"
                              if not api.key_env else f"uses {api.key_env} if present"),
                rate_limit=api.rate_limit or None,
                trust=Trust.VERIFIED if api.verified else Trust.DECLARED,
                source="providers.catalog",
                tags=api.tags,
                handler=lambda _name=api.name, **kwargs: self.call(_name, kwargs),
            )
            results.append(registry.register(descriptor))
        return results

    # -- usage -------------------------------------------------------------

    def _usage(self, name: str) -> Usage:
        return self.usage.setdefault(name, Usage())

    def usage_report(self) -> dict:
        return {name: use.to_dict() for name, use in self.usage.items()}

    def to_dict(self, *, include_secrets: bool = False) -> dict:
        providers = {}
        for name, spec in self.model_providers.items():
            ok, why = self.configured(name)
            providers[name] = {
                "kind": spec.kind,
                "base_url": spec.base_url,
                "cost": spec.cost.value,
                "free_tier": spec.free_tier,
                "configured": ok,
                "why": why,
                "docs": spec.docs,
                "notes": spec.notes,
                "models": [m.id for m in self.models_for(name)],
            }
            if include_secrets:
                providers[name]["key_env"] = spec.key_env
        return {
            "providers": providers,
            "apis": {
                api.name: {
                    "title": api.title,
                    "cost": "free",
                    "auth": api.auth,
                    "verified": api.verified,
                    "verified_note": api.verified_note,
                    "rate_limit": api.rate_limit,
                    "tags": list(api.tags),
                    "params": api.params,
                }
                for api in self.apis.values()
            },
            "fallback_chain": self.fallback_chain(),
            "usage": self.usage_report(),
        }
