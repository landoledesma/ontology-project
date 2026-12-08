from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

# Reference API list pricing (USD per 1,000,000 tokens): (input_per_1m, output_per_1m)
MODEL_PRICING_PER_1M_USD: dict[str, tuple[Decimal, Decimal]] = {
    # Google AI Studio / Vertex AI
    "gemini-4-hydrogen": (Decimal("1.50"), Decimal("7.50")),
    "gemini-4-neon": (Decimal("3.00"), Decimal("15.00")),
    "gemini-3.8-flash": (Decimal("0.75"), Decimal("3.75")),
    "gemini-3.5-flash-lite": (Decimal("0.30"), Decimal("2.50")),
    "gemini-3.1-flash-lite": (Decimal("0.25"), Decimal("1.50")),
    "gemini-2.5-flash-lite": (Decimal("0.10"), Decimal("0.40")),
    # Anthropic Direct & Microsoft Foundry - Anthropic Claude
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-haiku-5.5": (Decimal("0.10"), Decimal("0.50")),
    "claude-sonnet-5-5": (Decimal("3.00"), Decimal("15.00")),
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


def lookup_model_pricing(model_name: str) -> tuple[Decimal, Decimal]:
    """Return (input_usd_per_1m, output_usd_per_1m) using exact or prefix match."""
    low = model_name.strip().lower()
    if low in MODEL_PRICING_PER_1M_USD:
        return MODEL_PRICING_PER_1M_USD[low]
    for prefix, rates in MODEL_PRICING_PER_1M_USD.items():
        if low.startswith(prefix) or prefix in low:
            return rates
    return (Decimal("0.00"), Decimal("0.00"))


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
    in_rate, out_rate = lookup_model_pricing(model_name)
    million = Decimal("1000000")
    cr = max(0, int(cache_read_tokens))
    cw = max(0, int(cache_write_tokens))
    non_cached_in = max(0, int(input_tokens) - cr - cw)
    # Anthropic prompt caching multipliers: read = 0.1x input, 5-min write = 1.25x input
    cache_read_rate = in_rate * Decimal("0.10")
    cache_write_rate = in_rate * Decimal("1.25")
    cost = (
        (Decimal(non_cached_in) * in_rate / million)
        + (Decimal(cr) * cache_read_rate / million)
        + (Decimal(cw) * cache_write_rate / million)
        + (Decimal(max(0, int(output_tokens))) * out_rate / million)
    )
    return float(cost.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))
