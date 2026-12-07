from decimal import Decimal

import pytest

from llm_ledger.pricing import PriceTable, cost_micro, format_money, parse_money_to_micro

PRICE = {"input": Decimal("2.50"), "output": Decimal("10.00"), "cached_input": Decimal("1.25")}


def test_cost_simple():
    # 1M input + 1M output at $2.50/$10.00 -> $12.50 exactly.
    assert cost_micro(1_000_000, 1_000_000, 0, PRICE) == 12_500_000


def test_cost_small_amounts_no_float_drift():
    # 3 tokens in, 1 out: (3*2.50 + 1*10)/1e6 USD = 0.0000175 USD = 17.5 micro -> 18 (half-up).
    assert cost_micro(3, 1, 0, PRICE) == 18


def test_cost_cached_tokens_use_cached_price():
    # All input cached: 1M * $1.25 = $1.25.
    assert cost_micro(1_000_000, 0, 1_000_000, PRICE) == 1_250_000
    # Half cached: 500k*2.50 + 500k*1.25 = $1.875.
    assert cost_micro(1_000_000, 0, 500_000, PRICE) == 1_875_000


def test_cost_cached_without_cached_price_falls_back_to_input():
    price = {"input": Decimal("2.00"), "output": Decimal("8.00"), "cached_input": None}
    assert cost_micro(1_000_000, 0, 400_000, price) == 2_000_000


def test_format_money():
    assert format_money(12_500_000) == "$12.5000"
    assert format_money(0) == "$0.0000"
    assert format_money(18) == "$0.000018"


def test_parse_money_to_micro():
    assert parse_money_to_micro("50") == 50_000_000
    assert parse_money_to_micro("12.50") == 12_500_000
    assert parse_money_to_micro("$0.000001") == 1


def test_price_table_lookup_and_override(table):
    assert table.lookup("openai", "gpt-4o") is not None
    assert table.lookup("OpenAI", "gpt-4o") is not None  # case-insensitive
    assert table.lookup("openai", "no-such-model") is None
    assert table.as_of  # an "as of" date is always present

    table.merge_override({
        "as_of": "2027-01-01",
        "models": {"openai/gpt-4o": {"input": "9.99", "output": "9.99"}},
    })
    assert table.lookup("openai", "gpt-4o")["input"] == Decimal("9.99")


def test_parse_money_rejects_non_plain_amounts():
    # Regression: Decimal() alone accepts "NaN"/"Infinity"/"1e3" and
    # fails on "1,000"/"abc" with decimal.InvalidOperation, which the
    # CLI did not catch — users saw a traceback instead of an error.
    for bad in ["NaN", "Infinity", "-Infinity", "1e3", "1,000", "abc", "",
                "-5", "$", "12.50.1"]:
        with pytest.raises(ValueError):
            parse_money_to_micro(bad)
    with pytest.raises(ValueError):
        parse_money_to_micro("99999999999999999999")  # beyond SQLite range


def test_price_table_rejects_malformed_data():
    # Regression: malformed override files raised KeyError /
    # AttributeError / InvalidOperation out of PriceTable.
    with pytest.raises(ValueError):
        PriceTable([1, 2, 3])
    with pytest.raises(ValueError):
        PriceTable({"models": {"x/y": {"output": "1.0"}}})  # missing input
    with pytest.raises(ValueError):
        PriceTable({"models": {"x/y": {"input": "soon", "output": "1.0"}}})
    with pytest.raises(ValueError):
        PriceTable({"models": {"x/y": {"input": "-1", "output": "1.0"}}})
    with pytest.raises(ValueError):
        PriceTable({"models": {"x/y": "not an object"}})


def test_builtin_table_has_multiple_providers(table):
    providers = {key.split("/")[0] for key in table.models}
    assert {"openai", "anthropic", "google", "deepseek", "xai"} <= providers
