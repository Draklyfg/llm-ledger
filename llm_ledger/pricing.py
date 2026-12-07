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
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from importlib import resources
from pathlib import Path

MICRO_PER_DOLLAR = Decimal(1_000_000)
TOKENS_PER_UNIT = Decimal(1_000_000)


def _price_value(key: str, field: str, raw: dict) -> Decimal:
    if field not in raw:
        raise ValueError(f"price for {key!r} is missing {field!r}")
    try:
        value = Decimal(str(raw[field]))
    except InvalidOperation:
        raise ValueError(
            f"price for {key!r} has a non-numeric {field}: {raw[field]!r}"
        ) from None
    if not value.is_finite() or value < 0:
        raise ValueError(
            f"price for {key!r} has an invalid {field}: {raw[field]!r} "
            "(prices must be finite and not negative)")
    return value


class PriceTable:
    def __init__(self, data: dict):
        if not isinstance(data, dict):
            raise ValueError(
                "price table must be a JSON object with 'as_of' and 'models'")
        models = data.get("models", {})
        if not isinstance(models, dict):
            raise ValueError("price table 'models' must be an object "
                             "mapping 'provider/model' to prices")
        self.as_of: str = data.get("as_of", "unknown")
        self.models: dict[str, dict[str, Decimal | None]] = {}
        for key, raw in models.items():
            if not isinstance(raw, dict):
                raise ValueError(
                    f"price for {key!r} must be an object with "
                    "'input' and 'output'")
            self.models[key] = {
                "input": _price_value(key, "input", raw),
                "output": _price_value(key, "output", raw),
                "cached_input": (
                    _price_value(key, "cached_input", raw)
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


_AMOUNT_RE = re.compile(r"^\$?\d+(\.\d+)?$")


def parse_money_to_micro(text: str) -> int:
    """Parse a user amount like ``50`` or ``12.50`` into micro-dollars.

    Only plain decimal notation is accepted. ``Decimal`` alone would
    also swallow ``NaN``, ``Infinity`` and ``1e3``, and its failures
    surface as ``decimal.InvalidOperation`` instead of a readable
    error, so the shape is checked first.
    """
    cleaned = text.strip()
    if not _AMOUNT_RE.match(cleaned):
        raise ValueError(
            f"invalid amount: {text!r} (expected something like 50 or 12.50)")
    value = Decimal(cleaned.lstrip("$"))
    micro = (value * MICRO_PER_DOLLAR).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    if micro > 2**63 - 1:
        raise ValueError(f"amount is too large: {text!r}")
    return int(micro)
