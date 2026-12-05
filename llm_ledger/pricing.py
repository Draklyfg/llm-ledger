"""Price table loading and cost computation.

Prices are USD per 1,000,000 tokens. All money math uses Decimal and is
quantised to integer micro-dollars (1 USD = 1,000,000 micro-dollars), so
totals never accumulate binary floating point error.

Cached tokens are treated as a subset of input tokens: the cached portion
is billed at the model's cached-input price when one is listed, otherwise
at the regular input price.
"""

from __future__ import annotations

import json
from decimal import ROUND_HALF_UP, Decimal
from importlib import resources
from pathlib import Path

MICRO_PER_DOLLAR = Decimal(1_000_000)
TOKENS_PER_UNIT = Decimal(1_000_000)


class PriceTable:
    def __init__(self, data: dict):
        self.as_of: str = data.get("as_of", "unknown")
        self.models: dict[str, dict[str, Decimal | None]] = {}
        for key, raw in data.get("models", {}).items():
            self.models[key] = {
                "input": Decimal(str(raw["input"])),
                "output": Decimal(str(raw["output"])),
                "cached_input": (
                    Decimal(str(raw["cached_input"]))
                    if raw.get("cached_input") is not None
                    else None
                ),
            }
        # Case-insensitive fallback index on the full "provider/model" key.
        self._lower_index = {k.lower(): k for k in self.models}

    def lookup(self, provider: str, model: str) -> dict | None:
        key = f"{provider}/{model}"
        if key in self.models:
            return self.models[key]
        canonical = self._lower_index.get(key.lower())
        if canonical is not None:
            return self.models[canonical]
        return None

    def merge_override(self, data: dict) -> None:
        """Apply a user prices file on top of this table, per model."""
        other = PriceTable(data)
        for key, price in other.models.items():
            self.models[key] = price
        self._lower_index = {k.lower(): k for k in self.models}
        if data.get("as_of"):
            self.as_of = f"{self.as_of} (override {data['as_of']})"


def load_price_table(override_path: str | None = None) -> PriceTable:
    builtin = resources.files("llm_ledger").joinpath("data", "prices.json")
    with builtin.open("r", encoding="utf-8") as fh:
        table = PriceTable(json.load(fh))
    if override_path:
        with Path(override_path).open("r", encoding="utf-8") as fh:
            table.merge_override(json.load(fh))
    return table


def cost_micro(
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int,
    price: dict,
) -> int:
    """Cost of one usage row in integer micro-dollars, rounded half-up."""
    cached_price = price["cached_input"]
    if cached_price is None:
        cached_price = price["input"]
    uncached = input_tokens - cached_tokens
    usd = (
        Decimal(uncached) * price["input"]
        + Decimal(cached_tokens) * cached_price
        + Decimal(output_tokens) * price["output"]
    ) / TOKENS_PER_UNIT
    micro = (usd * MICRO_PER_DOLLAR).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(micro)


def format_money(micro: int) -> str:
    """Format integer micro-dollars for display."""
    dollars = Decimal(micro) / MICRO_PER_DOLLAR
    if dollars != 0 and abs(dollars) < Decimal("0.01"):
        return f"${dollars.quantize(Decimal('0.000001'))}"
    return f"${dollars.quantize(Decimal('0.0001'))}"


def parse_money_to_micro(text: str) -> int:
    """Parse a user amount like ``50`` or ``12.50`` into micro-dollars."""
    value = Decimal(text.strip().lstrip("$"))
    if value < 0:
        raise ValueError("amount must not be negative")
    micro = (value * MICRO_PER_DOLLAR).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(micro)
