"""Command line interface for llm-ledger (standard library argparse)."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

from . import __version__
from .ledger import Ledger, default_db_path, render_export, spend_micro, summarise, validate_entry
from .pricing import PriceTable, format_money, load_price_table, parse_money_to_micro
from .timeutil import format_ts, month_bounds, parse_timestamp, period_bounds

WARN_FRACTION = 0.80


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="llm-ledger",
        description="Track API usage and cost across LLM providers in one local ledger.",
    )
    parser.add_argument("--version", action="version", version=f"llm-ledger {__version__}")
    parser.add_argument("--db", help="path to the SQLite ledger file")
    parser.add_argument("--prices-file", help="JSON file with per-model price overrides")
    sub = parser.add_subparsers(dest="command", required=True)

    p_add = sub.add_parser("add", help="record one usage entry manually")
    p_add.add_argument("--provider", required=True)
    p_add.add_argument("--model", required=True)
    p_add.add_argument("--input-tokens", required=True, type=int)
    p_add.add_argument("--output-tokens", required=True, type=int)
    p_add.add_argument("--cached-tokens", type=int, default=0)
    p_add.add_argument("--timestamp", help="ISO 8601, UTC assumed (default: now)")
    p_add.add_argument("--key-label", default="", help="a name for the API key, never the secret")
    p_add.add_argument("--note", default="")

    p_import = sub.add_parser("import", help="bulk import usage rows from CSV or JSONL")
    p_import.add_argument("file")
    p_import.add_argument("--format", choices=["csv", "jsonl"], help="default: from file extension")

    p_summary = sub.add_parser("summary", help="totals and cost for a period")
    p_summary.add_argument("--period", choices=["day", "week", "month", "all"], default="month")
    p_summary.add_argument("--from", dest="date_from", help="start date/time (inclusive)")
    p_summary.add_argument("--to", dest="date_to", help="end date/time (exclusive)")
    p_summary.add_argument("--by", choices=["provider", "model", "key", "all"], default="provider",
                           help="grouping (default: provider)")

    p_budget = sub.add_parser("budget", help="manage monthly budgets")
    bsub = p_budget.add_subparsers(dest="budget_command", required=True)
    b_set = bsub.add_parser("set", help="set a monthly budget")
    scope = b_set.add_mutually_exclusive_group(required=True)
    scope.add_argument("--global", dest="global_scope", action="store_true", help="budget across all providers")
    scope.add_argument("--provider", help="budget for one provider")
    b_set.add_argument("--amount", required=True, help="monthly limit in USD, e.g. 50 or 12.50")
    b_list = bsub.add_parser("list", help="list budgets")
    b_rm = bsub.add_parser("remove", help="remove a budget")
    rscope = b_rm.add_mutually_exclusive_group(required=True)
    rscope.add_argument("--global", dest="global_scope", action="store_true")
    rscope.add_argument("--provider")

    p_check = sub.add_parser("check", help="check monthly spend against budgets")
    p_check.add_argument("--month", help="YYYY-MM (default: current month)")

    p_export = sub.add_parser("export", help="dump the ledger to CSV or JSONL")
    p_export.add_argument("--format", choices=["csv", "jsonl"], default="csv")
    p_export.add_argument("--out", help="output file (default: stdout)")
    p_export.add_argument("--from", dest="date_from")
    p_export.add_argument("--to", dest="date_to")

    sub.add_parser("prices", help="show the active price table")
    return parser


def evaluate_budgets(ledger: Ledger, table: PriceTable, rows) -> list[dict]:
    """Compare spend in ``rows`` against every configured budget."""
    results = []
    for scope, limit in ledger.list_budgets():
        provider = None if scope == "global" else scope
        spent, has_unpriced = spend_micro(rows, table, provider=provider)
        fraction = (spent / limit) if limit else 0.0
        if spent > 0 and spent >= limit:
            status = "EXCEEDED"
        elif fraction >= WARN_FRACTION:
            status = "WARNING"
        else:
            status = "OK"
        results.append({
            "scope": scope, "spent": spent, "limit": limit,
            "fraction": fraction, "status": status, "unpriced": has_unpriced,
        })
    return results


def budget_exit_code(results: list[dict]) -> int:
    if any(r["status"] == "EXCEEDED" for r in results):
        return 2
    if any(r["status"] == "WARNING" for r in results):
        return 1
    return 0


def print_budget_results(results: list[dict], stream) -> None:
    for r in results:
        pct = r["fraction"] * 100
        line = (f"budget {r['scope']}: {format_money(r['spent'])} of "
                f"{format_money(r['limit'])} ({pct:.1f}%) - {r['status']}")
        if r["unpriced"]:
            line += " (some rows unpriced, spend is a lower bound)"
        print(line, file=stream)


def resolve_range(args, default_period: str = "month"):
    if getattr(args, "date_from", None) or getattr(args, "date_to", None):
        start = parse_timestamp(args.date_from) if args.date_from else parse_timestamp("1970-01-01")
        end = parse_timestamp(args.date_to) if args.date_to else parse_timestamp("2999-01-01")
        return start, end
    if default_period == "all":
        return parse_timestamp("1970-01-01"), parse_timestamp("2999-01-01")
    return period_bounds(default_period)


def cmd_add(args, ledger: Ledger, table: PriceTable) -> int:
    entry = validate_entry({
        "provider": args.provider, "model": args.model,
        "input_tokens": args.input_tokens, "output_tokens": args.output_tokens,
        "cached_tokens": args.cached_tokens, "timestamp": args.timestamp,
        "key_label": args.key_label, "note": args.note,
    })
    ledger.add_entry(entry, source="manual")
    print(f"recorded {entry.provider}/{entry.model} at {format_ts(entry.ts)}: "
          f"{entry.input_tokens} in / {entry.output_tokens} out / {entry.cached_tokens} cached")
    return 0


def cmd_import(args, ledger: Ledger, table: PriceTable) -> int:
    fmt = args.format
    if fmt is None:
        suffix = Path(args.file).suffix.lower()
        fmt = "csv" if suffix == ".csv" else "jsonl"
    result = ledger.import_file(args.file, fmt)
    print(f"imported {result.added} new row(s), {result.duplicates} duplicate(s) skipped, "
          f"{len(result.errors)} rejected")
    for error in result.errors:
        print(f"  {error}", file=sys.stderr)
    return 1 if result.errors else 0


def cmd_summary(args, ledger: Ledger, table: PriceTable) -> int:
    start, end = resolve_range(args, default_period=args.period)
    rows = ledger.entries_between(start, end)
    grouped, unpriced = summarise(rows, table, by=args.by)
    print(f"period: {format_ts(start)} .. {format_ts(end)}  (prices as of {table.as_of})")
    if not grouped:
        print("no entries in this period")
    header = f"{'group':<46} {'calls':>6} {'input':>12} {'output':>12} {'cached':>12} {'cost':>18}"
    print(header)
    print("-" * len(header))
    total_cost = 0
    any_unpriced = False
    for row in grouped:
        if row.cost_micro is None:
            # No priced rows in this group at all.
            cost_text = "unpriced"
            any_unpriced = True
        else:
            total_cost += row.cost_micro
            cost_text = format_money(row.cost_micro)
            if row.has_unpriced:
                # Mixed group: priced subtotal plus a flag for the rest.
                cost_text += " + unpriced"
                any_unpriced = True
        print(f"{row.group:<46} {row.calls:>6} {row.input_tokens:>12} "
              f"{row.output_tokens:>12} {row.cached_tokens:>12} {cost_text:>18}")
    print("-" * len(header))
    total_text = format_money(total_cost) + (" + unpriced rows" if any_unpriced else "")
    print(f"{'TOTAL (priced rows)':<46} {sum(r.calls for r in grouped):>6} "
          f"{sum(r.input_tokens for r in grouped):>12} {sum(r.output_tokens for r in grouped):>12} "
          f"{sum(r.cached_tokens for r in grouped):>12} {total_text:>18}")
    if unpriced:
        print("\nunpriced models (no price in table, excluded from cost totals):")
        for provider, model in unpriced:
            print(f"  {provider}/{model}")
    results = evaluate_budgets(ledger, table, rows)
    if results:
        print()
        print_budget_results(results, sys.stdout)
    return budget_exit_code(results)


def resolve_provider_scope(ledger: Ledger, name: str) -> str:
    """Canonical budget scope for a provider name.

    Provider budgets are matched case-insensitively (spend reporting
    already compares providers that way), so ``OpenAI`` and ``openai``
    must not become two separate budgets, and removing with different
    casing must still find the budget. An existing scope keeps its
    stored spelling; new scopes are stored lowercased. The name
    ``global`` is reserved for the global budget.
    """
    wanted = name.strip()
    if wanted.lower() == "global":
        raise ValueError(
            "'global' is the global budget scope; use --global for it")
    for scope, _limit in ledger.list_budgets():
        if scope.lower() == wanted.lower():
            return scope
    return wanted.lower()


def cmd_budget(args, ledger: Ledger, table: PriceTable) -> int:
    if args.budget_command == "set":
        scope = "global" if args.global_scope else resolve_provider_scope(ledger, args.provider)
        limit = parse_money_to_micro(args.amount)
        ledger.set_budget(scope, limit)
        print(f"budget set: {scope} monthly limit {format_money(limit)}")
        return 0
    if args.budget_command == "list":
        budgets = ledger.list_budgets()
        if not budgets:
            print("no budgets configured")
        for scope, limit in budgets:
            print(f"{scope}: {format_money(limit)} per month")
        return 0
    if args.budget_command == "remove":
        scope = "global" if args.global_scope else resolve_provider_scope(ledger, args.provider)
        if ledger.remove_budget(scope):
            print(f"budget removed: {scope}")
            return 0
        print(f"no budget found for scope: {scope}", file=sys.stderr)
        return 1
    return 2


def cmd_check(args, ledger: Ledger, table: PriceTable) -> int:
    start, end = month_bounds(args.month)
    rows = ledger.entries_between(start, end)
    results = evaluate_budgets(ledger, table, rows)
    if not results:
        print("no budgets configured")
        return 0
    print(f"month: {format_ts(start)[:7]}")
    print_budget_results(results, sys.stdout)
    return budget_exit_code(results)


def cmd_export(args, ledger: Ledger, table: PriceTable) -> int:
    if args.date_from or args.date_to:
        start, end = resolve_range(args)
        rows = ledger.entries_between(start, end)
    else:
        rows = ledger.all_entries()
    text = render_export(rows, args.format)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"exported {len(rows)} row(s) to {args.out}")
    else:
        sys.stdout.write(text)
    return 0


def cmd_prices(args, ledger: Ledger, table: PriceTable) -> int:
    print(f"prices as of {table.as_of} (USD per 1,000,000 tokens)")
    print(f"{'model':<38} {'input':>10} {'output':>10} {'cached':>10}")
    for key in sorted(table.models):
        price = table.models[key]
        cached = f"{price['cached_input']}" if price["cached_input"] is not None else "-"
        print(f"{key:<38} {price['input']:>10} {price['output']:>10} {cached:>10}")
    return 0


HANDLERS = {
    "add": cmd_add, "import": cmd_import, "summary": cmd_summary,
    "budget": cmd_budget, "check": cmd_check, "export": cmd_export,
    "prices": cmd_prices,
}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    db_path = args.db or str(default_db_path())
    try:
        table = load_price_table(args.prices_file)
        ledger = Ledger(db_path)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        return HANDLERS[args.command](args, ledger, table)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        ledger.close()


if __name__ == "__main__":
    raise SystemExit(main())
