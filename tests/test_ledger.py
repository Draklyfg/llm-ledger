import json

import pytest

from llm_ledger.ledger import Ledger, render_export, spend_micro, summarise, validate_entry
from llm_ledger.timeutil import month_bounds, parse_timestamp

from .conftest import current_month_ts


def make_raw(**overrides):
    raw = {
        "timestamp": "2026-12-01T08:00:00Z",
        "provider": "openai",
        "model": "gpt-4o",
        "input_tokens": 1000,
        "output_tokens": 500,
        "cached_tokens": 0,
        "key_label": "work",
        "note": "",
    }
    raw.update(overrides)
    return raw


def test_validate_entry_rejects_bad_rows():
    with pytest.raises(ValueError):
        validate_entry(make_raw(provider=""))
    with pytest.raises(ValueError):
        validate_entry(make_raw(input_tokens=-5))
    with pytest.raises(ValueError):
        validate_entry(make_raw(input_tokens="lots"))
    with pytest.raises(ValueError):
        validate_entry(make_raw(cached_tokens=2000))  # cached > input
    with pytest.raises(ValueError):
        validate_entry(make_raw(timestamp="not a date"))


def test_import_dedupe_is_idempotent(ledger, tmp_path):
    path = tmp_path / "usage.csv"
    path.write_text(
        "timestamp,provider,model,input_tokens,output_tokens,cached_tokens,key_label,note\n"
        "2026-12-01T08:00:00Z,openai,gpt-4o,1000,500,0,work,first\n"
        "2026-12-01T09:00:00Z,deepseek,deepseek-chat,2000,100,0,home,second\n",
        encoding="utf-8",
    )
    first = ledger.import_file(path, "csv")
    assert (first.added, first.duplicates, len(first.errors)) == (2, 0, 0)
    second = ledger.import_file(path, "csv")
    assert (second.added, second.duplicates, len(second.errors)) == (0, 2, 0)
    assert len(ledger.all_entries()) == 2


def test_import_malformed_rows_reported_not_fatal(ledger, tmp_path):
    path = tmp_path / "mixed.jsonl"
    lines = [
        json.dumps(make_raw()),
        json.dumps(make_raw(input_tokens="oops", timestamp="2026-12-01T09:00:00Z")),
        "{not json",
        json.dumps(make_raw(model="gpt-4o-mini", timestamp="2026-12-01T10:00:00Z")),
        json.dumps(make_raw(provider="", timestamp="2026-12-01T11:00:00Z")),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = ledger.import_file(path, "jsonl")
    assert result.added == 2
    assert len(result.errors) == 3
    assert all(e.startswith("row ") for e in result.errors)


def test_manual_add_never_deduped(ledger):
    entry = validate_entry(make_raw())
    assert ledger.add_entry(entry, source="manual") is True
    assert ledger.add_entry(entry, source="manual") is True
    assert len(ledger.all_entries()) == 2


def test_summary_aggregation_and_unpriced(ledger, table):
    ledger.import_rows([
        make_raw(input_tokens=1_000_000, output_tokens=0),
        make_raw(input_tokens=1_000_000, output_tokens=0, timestamp="2026-12-01T09:00:00Z"),
        make_raw(provider="acme", model="mystery-1", input_tokens=10, output_tokens=10,
                 timestamp="2026-12-01T10:00:00Z"),
    ])
    start, end = parse_timestamp("2026-12-01"), parse_timestamp("2026-12-02")
    rows = ledger.entries_between(start, end)
    grouped, unpriced = summarise(rows, table, by="provider")
    by_group = {r.group: r for r in grouped}
    # 2M input tokens of gpt-4o at $2.50/1M = $5.00.
    assert by_group["openai"].cost_micro == 5_000_000
    assert by_group["openai"].calls == 2
    assert by_group["openai"].has_unpriced is False
    # Unpriced models surface explicitly, never as $0.
    assert by_group["acme"].cost_micro is None
    assert by_group["acme"].has_unpriced is True
    assert unpriced == [("acme", "mystery-1")]


def test_summary_mixed_group_keeps_priced_subtotal(ledger, table):
    # Regression: a group mixing priced and unpriced models must keep its
    # priced subtotal instead of collapsing the whole group to unpriced.
    ledger.import_rows([
        make_raw(provider="DeepSeek", model="deepseek-chat",
                 input_tokens=1_000_000, output_tokens=500_000),
        make_raw(provider="DeepSeek", model="deepseek-v4.1-flash",
                 input_tokens=1_000_000, output_tokens=500_000,
                 timestamp="2026-12-01T09:00:00Z"),
    ])
    grouped, unpriced = summarise(ledger.all_entries(), table, by="provider")
    assert len(grouped) == 1
    group = grouped[0]
    assert group.group == "DeepSeek"
    # deepseek-chat: 1M in at $0.28/1M + 500k out at $0.42/1M = $0.49.
    assert group.cost_micro == 490_000
    assert group.has_unpriced is True
    assert unpriced == [("DeepSeek", "deepseek-v4.1-flash")]


def test_summary_mixed_group_by_key(ledger, table):
    # Grouping by key label can also mix priced and unpriced models under
    # one group; the priced subtotal must survive there too.
    ledger.import_rows([
        make_raw(model="gpt-4o", input_tokens=1_000_000, output_tokens=0),
        make_raw(provider="acme", model="mystery-1", input_tokens=10,
                 output_tokens=10, timestamp="2026-12-01T09:00:00Z"),
    ])
    grouped, unpriced = summarise(ledger.all_entries(), table, by="key")
    assert len(grouped) == 1
    assert grouped[0].group == "work"
    assert grouped[0].cost_micro == 2_500_000
    assert grouped[0].has_unpriced is True
    assert unpriced == [("acme", "mystery-1")]


def test_export_round_trip(ledger, tmp_path):
    ledger.import_rows([make_raw(), make_raw(timestamp="2026-12-02T08:00:00Z", note="n2")])
    for fmt in ("csv", "jsonl"):
        text = render_export(ledger.all_entries(), fmt)
        path = tmp_path / f"out.{fmt}"
        path.write_text(text, encoding="utf-8")
        other = Ledger(tmp_path / f"other-{fmt}.db")
        result = other.import_file(path, fmt)
        assert result.added == 2 and not result.errors
        # And re-importing the export into the original ledger adds nothing.
        again = ledger.import_file(path, fmt)
        assert again.added == 0 and again.duplicates == 2
        other.close()


def test_import_jsonl_non_object_rows_are_per_row_errors(ledger, tmp_path):
    # Regression: a JSONL line that parses as JSON but is not an object
    # (42, "text", [..], null) used to crash the whole import with an
    # AttributeError, losing the valid rows too.
    path = tmp_path / "nonobj.jsonl"
    path.write_text(
        "42\n\"hello\"\n[1, 2]\nnull\n" + json.dumps(make_raw()) + "\n",
        encoding="utf-8",
    )
    result = ledger.import_file(path, "jsonl")
    assert result.added == 1
    assert len(result.errors) == 4
    assert all(e.startswith("row ") for e in result.errors)


def test_import_rows_must_carry_a_timestamp(ledger):
    # Regression: an imported row without a timestamp defaulted to the
    # current time, so its content hash changed between imports and the
    # same file imported twice added the row twice.
    raw = make_raw()
    del raw["timestamp"]
    result = ledger.import_rows([raw])
    assert result.added == 0
    assert len(result.errors) == 1 and "timestamp" in result.errors[0]
    # Manual validation (the add command) still defaults to now.
    assert validate_entry(raw) is not None


def test_import_hash_delimiter_collision(ledger):
    # Regression: the content hash joined fields with "|", so distinct
    # rows whose fields contained "|" in different places collided and
    # the second row was silently dropped as a duplicate.
    rows = [
        make_raw(provider="a|b", model="c"),
        make_raw(provider="a", model="b|c"),
    ]
    result = ledger.import_rows(rows)
    assert (result.added, result.duplicates) == (2, 0)
    again = ledger.import_rows(rows)
    assert (again.added, again.duplicates) == (0, 2)


def test_import_jsonl_with_bom(ledger, tmp_path):
    # Regression: CSV imports tolerated a UTF-8 BOM but JSONL imports
    # rejected the first row because of it.
    path = tmp_path / "bom.jsonl"
    path.write_bytes(b"\xef\xbb\xbf" + (json.dumps(make_raw()) + "\n").encode("utf-8"))
    result = ledger.import_file(path, "jsonl")
    assert result.added == 1 and not result.errors


def test_validate_entry_rejects_oversized_token_counts():
    with pytest.raises(ValueError, match="too large"):
        validate_entry(make_raw(input_tokens=2**63))
    with pytest.raises(ValueError):
        validate_entry([1, 2, 3])  # not a mapping at all


def test_budget_spend_uses_current_month(ledger, table):
    ledger.import_rows([make_raw(timestamp=current_month_ts(), input_tokens=1_000_000,
                                 output_tokens=0)])
    start, end = month_bounds("")
    rows = ledger.entries_between(start, end)
    spent, has_unpriced = spend_micro(rows, table, provider="openai")
    assert spent == 2_500_000 and has_unpriced is False
    spent_all, _ = spend_micro(rows, table)
    assert spent_all == 2_500_000
