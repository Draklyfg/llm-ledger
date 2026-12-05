# llm-ledger

[![CI](https://github.com/Draklyfg/llm-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/Draklyfg/llm-ledger/actions/workflows/ci.yml)

**English** | [简体中文](README.zh-CN.md)

Track API usage and cost across multiple LLM providers in one local ledger.

`llm-ledger` is a small command-line tool that records token usage from any
provider — OpenAI, Anthropic, Google, DeepSeek, xAI, or your own — into a
single SQLite database on your machine, prices it from a built-in table,
and answers the questions that matter at the end of the month: what did I
spend, on which provider, with which key, and am I about to cross my budget?

No account, no network calls, no telemetry. Your usage data never leaves
the machine.

## Features

- **One ledger for every provider.** Manual entries and bulk imports share
  one schema: timestamp, provider, model, input/output/cached tokens, an
  API-key label (a name you choose — never the secret), and a note.
- **Exact money math.** Token counts are integers and money is computed
  with `Decimal`, stored and summed as integer micro-dollars. Totals do
  not drift.
- **Built-in price table** (USD per 1M tokens, input/output/cached) for
  current models from OpenAI, Anthropic, Google, DeepSeek and xAI, dated
  in the file and overridable with your own prices file. Models with no
  price are reported as *unpriced* — never silently counted as $0. A
  summary group that mixes priced and unpriced models shows its priced
  subtotal flagged with `+ unpriced`, and that subtotal is included in
  the totals; only a group with no priced models at all shows a bare
  `unpriced`.
- **Idempotent imports.** Every imported row is hashed on its content;
  re-importing the same file adds nothing. Malformed rows are rejected
  with a per-row report instead of aborting the import.
- **Budgets, before the bill surprises you.** Set a monthly budget
  globally or per provider. `summary` and `check` start warning at 80%
  and fail loudly once you are over.
- **Round-trip exports.** Dump the ledger to CSV or JSONL — the same
  format the importer accepts, so an export can be re-imported as-is.

## Install

Requires Python 3.11 or newer. No runtime dependencies beyond the
standard library.

```sh
pip install .
llm-ledger --help
```

For development:

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
```

## Quick start

```sh
# Record one call by hand
llm-ledger add --provider openai --model gpt-4o \
    --input-tokens 12500 --output-tokens 830 --cached-tokens 4000 \
    --key-label work --note "weekly report draft"

# Import a usage file (CSV or JSONL)
llm-ledger import usage-december.csv

# What did this month cost, grouped by provider?
llm-ledger summary --period month --by provider

# Set a budget and check it
llm-ledger budget set --global --amount 50
llm-ledger check
```

The ledger lives at `$LLM_LEDGER_DB`, or `--db PATH`, or by default at
`~/.local/share/llm-ledger/ledger.db` (honouring `$XDG_DATA_HOME`).

## Commands

| Command | Purpose |
| --- | --- |
| `add` | Record one usage entry manually. |
| `import FILE` | Bulk import CSV or JSONL rows; duplicates are skipped, bad rows are reported per row. Exit code 1 if any row was rejected. |
| `summary` | Totals by provider, model, key label, or all three, for `--period day\|week\|month\|all` or an explicit `--from`/`--to` range. |
| `budget set/list/remove` | Manage monthly budgets, global or per provider. |
| `check` | Compare this month's spend (or `--month YYYY-MM`) with the budgets. |
| `export` | Dump the ledger to CSV or JSONL. |
| `prices` | Show the active price table and its "as of" date. |

Exit codes for `summary` and `check`: `0` within budget, `1` at or above
the 80% warning threshold, `2` over budget.

## Import format

CSV with a header row, or one JSON object per line (JSONL). Fields:

```text
timestamp,provider,model,input_tokens,output_tokens,cached_tokens,key_label,note
2026-12-01T08:30:00Z,openai,gpt-4o,12500,830,4000,work,weekly report draft
```

- `timestamp` — ISO 8601; offsets are converted to UTC, naive values are
  treated as UTC. A bare date means the start of that day.
- `cached_tokens` — the part of `input_tokens` served from the provider's
  prompt cache. It must not exceed `input_tokens`.
- `cached_tokens`, `key_label` and `note` are optional.

## Prices and overrides

The built-in table is `llm_ledger/data/prices.json`, labelled with an
`as_of` date. Prices are reference list prices; providers change them
without notice, so check the date and override what differs:

```json
{
  "as_of": "2027-01-15",
  "models": {
    "openai/gpt-4o": { "input": "2.00", "output": "8.00", "cached_input": "1.00" },
    "my-provider/my-model": { "input": "0.50", "output": "1.50" }
  }
}
```

```sh
llm-ledger --prices-file my-prices.json summary
```

An override replaces the listed models and can add new ones; everything
else falls back to the built-in table. When a model has no
`cached_input` price, cached tokens are billed at the input price.

## Design notes

- Storage is a single SQLite file via the standard-library `sqlite3`
  module. Two tables: `entries` and `budgets`.
- Imported rows carry a SHA-256 hash of their canonical content with a
  uniqueness constraint — that is what makes imports idempotent. Manual
  `add` entries include a random nonce in the hash, so logging the same
  call twice by hand never drops the second entry.
- Costs are computed from the price table at report time, so fixing a
  price re-prices history consistently.

## Limitations

- Usage is recorded, not collected: there is no automatic polling of
  provider billing APIs. Feed the ledger from your own exports or logs.
- One currency (USD) and one budget period (calendar month, UTC).
- Prices are list prices; negotiated discounts and free tiers are not
  modelled — use a prices override to match your contract.

## License

MIT — see [LICENSE](LICENSE).
