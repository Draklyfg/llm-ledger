import json

from llm_ledger.cli import main

from .conftest import current_month_ts


def run(db, *argv):
    return main(["--db", str(db), *argv])


def add_big_entry(db, tokens=1_000_000):
    return run(db, "add", "--provider", "openai", "--model", "gpt-4o",
               "--input-tokens", str(tokens), "--output-tokens", "0",
               "--timestamp", current_month_ts(), "--key-label", "work")


def test_add_summary_prices_flow(tmp_path, capsys):
    db = tmp_path / "cli.db"
    assert add_big_entry(db) == 0
    capsys.readouterr()
    assert run(db, "summary", "--period", "month", "--by", "provider") == 0
    out = capsys.readouterr().out
    assert "openai" in out and "$2.5000" in out
    assert run(db, "prices") == 0
    out = capsys.readouterr().out
    assert "gpt-4o" in out and "as of" in out


def test_check_ok_warn_exceeded(tmp_path, capsys):
    db = tmp_path / "cli.db"
    add_big_entry(db)  # spends exactly $2.50 this month
    capsys.readouterr()
    assert run(db, "budget", "set", "--global", "--amount", "10") == 0
    assert run(db, "check") == 0  # 25% -> OK
    assert run(db, "budget", "set", "--global", "--amount", "3") == 0
    assert run(db, "check") == 1  # 83% -> WARNING
    out = capsys.readouterr().out
    assert "WARNING" in out
    assert run(db, "budget", "set", "--global", "--amount", "2") == 0
    assert run(db, "check") == 2  # 125% -> EXCEEDED
    out = capsys.readouterr().out
    assert "EXCEEDED" in out
    # summary surfaces the same state in its exit code
    assert run(db, "summary", "--period", "month") == 2


def test_budget_provider_scope_and_remove(tmp_path, capsys):
    db = tmp_path / "cli.db"
    add_big_entry(db)
    assert run(db, "budget", "set", "--provider", "deepseek", "--amount", "1") == 0
    assert run(db, "check") == 0  # no deepseek spend, provider budget untouched
    assert run(db, "budget", "list") == 0
    out = capsys.readouterr().out
    assert "deepseek" in out
    assert run(db, "budget", "remove", "--provider", "deepseek") == 0
    assert run(db, "budget", "remove", "--provider", "deepseek") == 1


def test_summary_mixed_group_total_includes_priced_part(tmp_path, capsys):
    # Regression for the reviewer repro: one unpriced DeepSeek model must
    # not erase the priced deepseek-chat spend from the group or the total.
    db = tmp_path / "cli.db"
    assert run(db, "add", "--provider", "DeepSeek", "--model", "deepseek-v4.1-flash",
               "--input-tokens", "1000000", "--output-tokens", "500000") == 0
    assert run(db, "add", "--provider", "DeepSeek", "--model", "deepseek-chat",
               "--input-tokens", "1000000", "--output-tokens", "500000") == 0
    capsys.readouterr()
    assert run(db, "summary", "--period", "all", "--by", "provider") == 0
    out = capsys.readouterr().out
    group_line = next(line for line in out.splitlines() if line.startswith("DeepSeek"))
    assert "$0.4900 + unpriced" in group_line
    total_line = next(line for line in out.splitlines() if line.startswith("TOTAL"))
    assert "$0.4900" in total_line
    # The unpriced model is still listed separately.
    assert "DeepSeek/deepseek-v4.1-flash" in out
    # Grouped by model, the priced model keeps its full cost as well.
    assert run(db, "summary", "--period", "all", "--by", "model") == 0
    out = capsys.readouterr().out
    total_line = next(line for line in out.splitlines() if line.startswith("TOTAL"))
    assert "$0.4900" in total_line


def test_summary_fully_unpriced_group_has_no_fake_zero(tmp_path, capsys):
    db = tmp_path / "cli.db"
    assert run(db, "add", "--provider", "acme", "--model", "mystery-1",
               "--input-tokens", "10", "--output-tokens", "10") == 0
    capsys.readouterr()
    assert run(db, "summary", "--period", "all", "--by", "provider") == 0
    out = capsys.readouterr().out
    group_line = next(line for line in out.splitlines() if line.startswith("acme"))
    assert "unpriced" in group_line and "$" not in group_line


def test_import_and_export_via_cli(tmp_path, capsys):
    db = tmp_path / "cli.db"
    src = tmp_path / "in.jsonl"
    row = {"timestamp": "2026-12-01T08:00:00Z", "provider": "deepseek",
           "model": "deepseek-chat", "input_tokens": 100, "output_tokens": 50,
           "cached_tokens": 0, "key_label": "home", "note": "x"}
    src.write_text(json.dumps(row) + "\n" + json.dumps({**row, "input_tokens": "bad"}) + "\n",
                   encoding="utf-8")
    assert run(db, "import", str(src)) == 1  # one bad row -> exit 1, good row kept
    out = capsys.readouterr().out
    assert "imported 1 new row(s)" in out
    assert run(db, "import", str(src)) == 1
    out = capsys.readouterr().out
    assert "imported 0 new row(s), 1 duplicate(s)" in out
    target = tmp_path / "out.jsonl"
    assert run(db, "export", "--format", "jsonl", "--out", str(target)) == 0
    exported = [json.loads(line) for line in target.read_text().splitlines()]
    assert len(exported) == 1 and exported[0]["provider"] == "deepseek"
