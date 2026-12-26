"""Catalog of callable-ai AIModel definitions and lookup helpers."""

from __future__ import annotations

from dataclasses import replace

from callable_ai import AIModel

from perfectcrew.core.config import get_api_key

_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


def _openrouter_model(
    *,
    name: str,
    input_tokens_cost_usd: float,
    input_tokens_cached_cost_usd: float,
    input_tokens_cache_write_cost_usd: float,
    output_tokens_cost_usd: float,
    output_tokens_reasoning_cost_usd: float,
    # OpenRouter falls back to Exa auto ($7 / 1k requests) when a provider has no native web search.
    web_search_cost_usd: float | None = 7.0,
    openrouter_providers: list[str] | None = None,
) -> AIModel:
    return AIModel(
        name=name,
        api_key="",
        provider="openrouter",
        base_url=_OPENROUTER_BASE_URL,
        extra_headers={"X-Title": "Perfect Crew"},
        input_tokens_cost_usd=input_tokens_cost_usd,
        input_tokens_cached_cost_usd=input_tokens_cached_cost_usd,
        input_tokens_cache_write_cost_usd=input_tokens_cache_write_cost_usd,
        output_tokens_cost_usd=output_tokens_cost_usd,
        output_tokens_reasoning_cost_usd=output_tokens_reasoning_cost_usd,
        web_search_cost_usd=web_search_cost_usd,
        openrouter_providers=openrouter_providers,
        # Keep callable-ai's returned spend in USD (default usd_to_inr_rate is 110).
        usd_to_inr_rate=1,
    )


def _google_model(
    *,
    name: str,
    input_tokens_cost_usd: float,
    input_tokens_cached_cost_usd: float,
    input_tokens_cache_write_cost_usd: float,
    output_tokens_cost_usd: float,
    output_tokens_reasoning_cost_usd: float,
    web_search_cost_usd: float | None = 14.0,
) -> AIModel:
    return AIModel(
        name=name,
        api_key="",
        provider="google",
        input_tokens_cost_usd=input_tokens_cost_usd,
        input_tokens_cached_cost_usd=input_tokens_cached_cost_usd,
        input_tokens_cache_write_cost_usd=input_tokens_cache_write_cost_usd,
        output_tokens_cost_usd=output_tokens_cost_usd,
        output_tokens_reasoning_cost_usd=output_tokens_reasoning_cost_usd,
        web_search_cost_usd=web_search_cost_usd,
        # Keep callable-ai's returned spend in USD (default usd_to_inr_rate is 110).
        usd_to_inr_rate=1,
    )


_GPT63_ASTRA = _openrouter_model(
    name="openai/gpt-6.3-astra",
    input_tokens_cost_usd=8.0,
    input_tokens_cached_cost_usd=0.4,
    input_tokens_cache_write_cost_usd=10.0,
    output_tokens_cost_usd=40.0,
    output_tokens_reasoning_cost_usd=40.0,
    web_search_cost_usd=10.0,
)

# Gemini Neon & Helium use direct Google Gemini API access (not OpenRouter)
# because their OpenRouter endpoints are unavailable in Asia Pacific.
_GEMINI_HELIUM = _google_model(
    name="gemini-helium",
    input_tokens_cost_usd=1.5,
    input_tokens_cached_cost_usd=0.075,
    input_tokens_cache_write_cost_usd=1.5,
    output_tokens_cost_usd=7.5,
    output_tokens_reasoning_cost_usd=7.5,
    web_search_cost_usd=14.0,
)

_GEMINI_NEON = _google_model(
    name="gemini-4-neon",
    input_tokens_cost_usd=3.0,
    input_tokens_cached_cost_usd=0.15,
    input_tokens_cache_write_cost_usd=3.0,
    output_tokens_cost_usd=15.0,
    output_tokens_reasoning_cost_usd=15.0,
    web_search_cost_usd=14.0,
)

_CLAUDE_SONNET_55 = _openrouter_model(
    name="anthropic/claude-sonnet-5.5",
    input_tokens_cost_usd=2.0,
    input_tokens_cached_cost_usd=0.1,
    input_tokens_cache_write_cost_usd=2.5,
    output_tokens_cost_usd=10.0,
    output_tokens_reasoning_cost_usd=10.0,
    web_search_cost_usd=10.0,
)

_CLAUDE_OPUS_55 = _openrouter_model(
    name="anthropic/claude-opus-5.5",
    input_tokens_cost_usd=4.0,
    input_tokens_cached_cost_usd=0.2,
    input_tokens_cache_write_cost_usd=5.0,
    output_tokens_cost_usd=20.0,
    output_tokens_reasoning_cost_usd=20.0,
    web_search_cost_usd=10.0,
)

_MUSE_EMBER = _openrouter_model(
    name="meta/muse-ember-1.1",
    input_tokens_cost_usd=0.07,
    input_tokens_cached_cost_usd=0.002,
    input_tokens_cache_write_cost_usd=0.07,
    output_tokens_cost_usd=0.35,
    output_tokens_reasoning_cost_usd=0.35,
)

_MUSE_SPARK = _openrouter_model(
    name="meta/muse-spark-1.3",
    input_tokens_cost_usd=1.25,
    input_tokens_cached_cost_usd=0.15,
    input_tokens_cache_write_cost_usd=1.25,
    output_tokens_cost_usd=4.25,
    output_tokens_reasoning_cost_usd=4.25,
)

_MUSE_SPARK_OPEN = _openrouter_model(
    name="meta/muse-spark-open",
    input_tokens_cost_usd=1.25,
    input_tokens_cached_cost_usd=0.15,
    input_tokens_cache_write_cost_usd=1.25,
    output_tokens_cost_usd=4.25,
    output_tokens_reasoning_cost_usd=4.25,
)

AUDITION_MODELS: list[AIModel] = [
    _GPT63_ASTRA,
    _GEMINI_HELIUM,
    _GEMINI_NEON,
    _CLAUDE_SONNET_55,
    _CLAUDE_OPUS_55,
    _MUSE_EMBER,
    _MUSE_SPARK,
    _MUSE_SPARK_OPEN,
]


def _get_model(name: str) -> AIModel:
    for model in AUDITION_MODELS:
        if model.name == name:
            return model
    raise ValueError(f"Unknown model '{name}'. Add it in core/ai_models.py.")


def resolve_ai_model(name: str) -> AIModel:
    model = _get_model(name)
    api_key = get_api_key(model.provider)
    if not api_key:
        raise ValueError(
            f"Missing API key for '{model.name}' (provider: {model.provider}). "
            "Add your key in Settings or set OPENROUTER_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY."
        )
    return replace(model, api_key=api_key)
