from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP


@dataclass(frozen=True)
class ModelPricingRates:
    """Official API token pricing rates in USD per 1,000,000 tokens."""

    input_per_1m: Decimal
    output_per_1m: Decimal
    cache_write_5m_per_1m: Decimal
    cache_read_per_1m: Decimal


# Reference API list pricing (USD per 1,000,000 tokens): (input_per_1m, output_per_1m)
MODEL_PRICING_PER_1M_USD: dict[str, tuple[Decimal, Decimal]] = {
    # Google AI Studio / Vertex AI
    "gemini-4-hydrogen": (Decimal("1.50"), Decimal("7.50")),
    "gemini-4-neon": (Decimal("3.00"), Decimal("15.00")),
    "gemini-3.8-flash": (Decimal("0.75"), Decimal("3.75")),
    "gemini-3.5-flash-lite": (Decimal("0.30"), Decimal("2.50")),
    "gemini-3.1-flash-lite": (Decimal("0.25"), Decimal("1.50")),
    "gemini-2.5-flash-lite": (Decimal("0.10"), Decimal("0.40")),
    # Anthropic Direct & Microsoft Foundry - Anthropic Claude 5.5 family (official rates)
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-haiku-5.5": (Decimal("0.10"), Decimal("0.50")),
    "claude-sonnet-5-5": (Decimal("2.00"), Decimal("10.00")),
    "claude-sonnet-5.5": (Decimal("2.00"), Decimal("10.00")),
    "claude-opus-5-5": (Decimal("4.00"), Decimal("20.00")),
    "claude-opus-5.5": (Decimal("4.00"), Decimal("20.00")),
    "claude-haiku-4-5": (Decimal("1.00"), Decimal("5.00")),
    # Microsoft Foundry - OpenAI GPT-6 / GPT-5
    "gpt-6-luna": (Decimal("0.10"), Decimal("0.50")),
    "gpt-6.1-terra": (Decimal("1.00"), Decimal("5.00")),
    "gpt-5.4-mini": (Decimal("0.25"), Decimal("2.00")),
    "gpt-5.4-nano": (Decimal("0.05"), Decimal("0.40")),
    "gpt-4.1-mini": (Decimal("0.40"), Decimal("1.60")),
    # Offline deterministic mock
    "mock-analyst-v1": (Decimal("0.00"), Decimal("0.00")),
}

# Explicit cache read multipliers where Anthropic differs from 0.10x (Claude 5.5 Sonnet/Opus = 0.05x input)
_CACHE_READ_MULTIPLIER_OVERRIDES: dict[str, Decimal] = {
    "claude-sonnet-5-5": Decimal("0.05"),
    "claude-sonnet-5.5": Decimal("0.05"),
    "claude-opus-5-5": Decimal("0.05"),
    "claude-opus-5.5": Decimal("0.05"),
}


def lookup_model_pricing(model_name: str) -> tuple[Decimal, Decimal]:
    """Return (input_usd_per_1m, output_usd_per_1m) using exact or prefix match."""
    low = model_name.strip().lower()
    if low in MODEL_PRICING_PER_1M_USD:
        return MODEL_PRICING_PER_1M_USD[low]
    for prefix, rates in MODEL_PRICING_PER_1M_USD.items():
        if low.startswith(prefix) or prefix in low:
            return rates
    return (Decimal("0.00"), Decimal("0.00"))


def lookup_model_detailed_pricing(model_name: str) -> ModelPricingRates:
    """Return exact (input, output, cache_write_5m, cache_read) USD per 1M tokens."""
    in_rate, out_rate = lookup_model_pricing(model_name)
    low = model_name.strip().lower()
    read_mult = Decimal("0.10")
    for prefix, mult in _CACHE_READ_MULTIPLIER_OVERRIDES.items():
        if low == prefix or low.startswith(prefix) or prefix in low:
            read_mult = mult
            break
    return ModelPricingRates(
        input_per_1m=in_rate,
        output_per_1m=out_rate,
        cache_write_5m_per_1m=in_rate * Decimal("1.25"),
        cache_read_per_1m=in_rate * read_mult,
    )


def langfuse_custom_model_definitions() -> list[dict[str, object]]:
    """Build Langfuse v4 POST /api/public/models payloads for Claude 5.5 models.

    Uses exact per-token USD prices matching Pydantic AI OpenTelemetry usageDetails keys:
    input, output, input_cached_tokens, input_cache_creation, and thinking_tokens (0 since
    Anthropic already includes thinking tokens inside output_tokens).
    """
    specs = [
        ("claude-haiku-5-5", r"(?i)^(claude-haiku-5[-.]5.*)$"),
        ("claude-sonnet-5-5", r"(?i)^(claude-sonnet-5[-.]5.*)$"),
        ("claude-opus-5-5", r"(?i)^(claude-opus-5[-.]5.*)$"),
    ]
    million = Decimal("1000000")
    definitions: list[dict[str, object]] = []
    for model_name, match_pattern in specs:
        rates = lookup_model_detailed_pricing(model_name)
        prices = {
            "input": float(rates.input_per_1m / million),
            "output": float(rates.output_per_1m / million),
            "input_cached_tokens": float(rates.cache_read_per_1m / million),
            "input_cache_creation": float(rates.cache_write_5m_per_1m / million),
            "thinking_tokens": 0.0,
        }
        definitions.append(
            {
                "modelName": model_name,
                "matchPattern": match_pattern,
                "unit": "TOKENS",
                "tokenizerId": "claude",
                "pricingTiers": [
                    {
                        "name": "Standard",
                        "isDefault": True,
                        "priority": 0,
                        "conditions": [],
                        "prices": prices,
                    }
                ],
            }
        )
    return definitions


def estimate_run_cost_usd(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    """Estimate exact USD cost for a single agent run using Decimal arithmetic.

    Note: Pydantic AI RunUsage.input_tokens includes cached tokens on Anthropic/OpenAI,
    so non-cached input tokens are computed safely as max(0, input_tokens - cache_read - cache_write).
    """
    rates = lookup_model_detailed_pricing(model_name)
    million = Decimal("1000000")
    cr = max(0, int(cache_read_tokens))
    cw = max(0, int(cache_write_tokens))
    non_cached_in = max(0, int(input_tokens) - cr - cw)
    cost = (
        (Decimal(non_cached_in) * rates.input_per_1m / million)
        + (Decimal(cr) * rates.cache_read_per_1m / million)
        + (Decimal(cw) * rates.cache_write_5m_per_1m / million)
        + (Decimal(max(0, int(output_tokens))) * rates.output_per_1m / million)
    )
    return float(cost.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))
