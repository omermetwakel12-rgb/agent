"""Provider and model catalogue.

Two kinds of provider live here:

* ``model`` providers run the language model (Anthropic, OpenAI, Gemini,
  DeepSeek, OpenRouter, LiteLLM, local Ollama).
* ``api`` providers are the free public data services JARVIS can call
  (weather, exchange rates, Wikipedia, Hacker News, arXiv, GitHub).

Nothing here is a performance claim. ``verified`` is true only when the service
actually answered a request from this repository.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..tools.schema import CostTier


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    kind: str  # "model" | "api"
    base_url: str
    auth: str = "none"  # none | bearer | header | query
    key_env: str | None = None
    free_tier: str = ""
    cost: CostTier = CostTier.FREE
    docs: str = ""
    notes: str = ""
    verified: bool = False
    verified_note: str = "not called from this repository yet"


@dataclass(frozen=True)
class ModelSpec:
    id: str
    provider: str
    label: str
    context: int = 0
    cost: CostTier = CostTier.PAID
    note: str = ""


MODEL_PROVIDERS: dict[str, ProviderSpec] = {
    "anthropic": ProviderSpec(
        "anthropic", "model", "https://api.anthropic.com/v1", "header", "ANTHROPIC_API_KEY",
        "no free tier; paid tokens", CostTier.PAID, "https://docs.anthropic.com",
    ),
    "openai": ProviderSpec(
        "openai", "model", "https://api.openai.com/v1", "bearer", "OPENAI_API_KEY",
        "no free tier; paid tokens", CostTier.PAID, "https://platform.openai.com/docs",
    ),
    "gemini": ProviderSpec(
        "gemini", "model", "https://generativelanguage.googleapis.com/v1beta", "query", "GEMINI_API_KEY",
        "free tier with daily caps on some models", CostTier.FREE_QUOTA, "https://ai.google.dev",
        notes="free tier is rate limited",
    ),
    "deepseek": ProviderSpec(
        "deepseek", "model", "https://api.deepseek.com/v1", "bearer", "DEEPSEEK_API_KEY",
        "paid; promotional credit sometimes available", CostTier.PAID, "https://api-docs.deepseek.com",
    ),
    "openrouter": ProviderSpec(
        "openrouter", "model", "https://openrouter.ai/api/v1", "bearer", "OPENROUTER_API_KEY",
        "some models are free with daily caps", CostTier.FREE_QUOTA, "https://openrouter.ai/docs",
        notes="routing to a :free model costs nothing; any other route spends credits",
    ),
    "litellm": ProviderSpec(
        "litellm", "model", "http://localhost:4000", "none", None,
        "self-hosted proxy; cost is whatever it proxies", CostTier.FREE, "https://docs.litellm.ai",
        notes="a gateway, not a free model source",
    ),
    "ollama": ProviderSpec(
        "ollama", "model", "http://localhost:11434", "none", None,
        "fully local and free", CostTier.FREE, "https://github.com/ollama/ollama",
    ),
}

MODELS: tuple[ModelSpec, ...] = (
    ModelSpec("claude-sonnet-4-5", "anthropic", "Claude Sonnet", 200_000, CostTier.PAID),
    ModelSpec("claude-haiku-4-5", "anthropic", "Claude Haiku", 200_000, CostTier.PAID),
    ModelSpec("gpt-5", "openai", "GPT-5", 400_000, CostTier.PAID),
    ModelSpec("gpt-5-mini", "openai", "GPT-5 mini", 400_000, CostTier.PAID),
    ModelSpec("gemini-2.5-flash", "gemini", "Gemini Flash", 1_000_000, CostTier.FREE_QUOTA, "free tier capped"),
    ModelSpec("deepseek-chat", "deepseek", "DeepSeek Chat", 128_000, CostTier.PAID),
    ModelSpec("openrouter/auto", "openrouter", "OpenRouter auto", 0, CostTier.PAID, "auto picks a paid model"),
    ModelSpec("qwen3:8b", "ollama", "Qwen3 8B (local)", 32_000, CostTier.FREE),
    ModelSpec("llama3.2:3b", "ollama", "Llama 3.2 3B (local)", 128_000, CostTier.FREE),
)


@dataclass(frozen=True)
class FreeApi:
    name: str
    title: str
    description: str
    url_template: str
    auth: str = "none"
    key_env: str | None = None
    rate_limit: str = ""
    tags: tuple[str, ...] = ()
    params: dict = field(default_factory=dict)
    verified: bool = False
    verified_note: str = "not called from this repository yet"


FREE_APIS: dict[str, FreeApi] = {
    "open-meteo": FreeApi(
        "open-meteo", "Weather",
        "Current weather and forecast by latitude/longitude. No key, no signup.",
        "https://api.open-meteo.com/v1/forecast?latitude={latitude}&longitude={longitude}"
        "&current=temperature_2m,wind_speed_10m",
        rate_limit="~10k requests/day without a key",
        tags=("weather", "forecast", "location"),
        params={"latitude": "float", "longitude": "float"},
        verified=True,
        verified_note="answered a live request from this repository (see docs/jarvis/benchmark.md)",
    ),
    "frankfurter": FreeApi(
        "frankfurter", "Exchange rates",
        "Daily reference exchange rates from the ECB.",
        "https://api.frankfurter.app/latest?from={from}&to={to}",
        rate_limit="polite use, no key",
        tags=("currency", "finance"),
        params={"from": "str", "to": "str"},
        verified=True,
        verified_note="answered a live request from this repository (see docs/jarvis/benchmark.md)",
    ),
    "wikipedia": FreeApi(
        "wikipedia", "Wikipedia summary",
        "Article summary from the REST API, any language edition.",
        "https://{lang}.wikipedia.org/api/rest_v1/page/summary/{title}",
        rate_limit="polite use, no key",
        tags=("research", "encyclopedia"),
        params={"lang": "str", "title": "str"},
        verified=True,
        verified_note="answered a live request from this repository (see docs/jarvis/benchmark.md)",
    ),
    "hackernews": FreeApi(
        "hackernews", "Hacker News search",
        "Algolia-backed full-text search over Hacker News stories and comments.",
        "https://hn.algolia.com/api/v1/search?query={query}&hitsPerPage=10",
        rate_limit="~10k requests/hour",
        tags=("news", "tech", "research"),
        params={"query": "str"},
        verified=True,
        verified_note="answered a live request from this repository (see docs/jarvis/benchmark.md)",
    ),
    "arxiv": FreeApi(
        "arxiv", "arXiv search",
        "Atom feed search over arXiv preprints.",
        "https://export.arxiv.org/api/query?search_query=all:{query}&max_results=5",
        rate_limit="1 request every 3 seconds",
        tags=("research", "papers", "science"),
        params={"query": "str"},
        verified=True,
        verified_note="answered on retry (first attempt timed out); returns XML, see docs/jarvis/benchmark.md",
    ),
    "github": FreeApi(
        "github", "GitHub search",
        "Search repositories through the GitHub REST API.",
        "https://api.github.com/search/repositories?q={query}&per_page=10",
        auth="header",
        key_env="GITHUB_TOKEN",
        rate_limit="60/hour anonymous, 5000/hour with a token",
        tags=("code", "github", "research"),
        params={"query": "str"},
    ),
}
