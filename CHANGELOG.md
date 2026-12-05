# Changelog

**English** | [简体中文](CHANGELOG.zh-CN.md)

All notable changes to this project are documented in this file. The
format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic
Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-05

First release.

### Added

- `add` command to record a single usage entry by hand: provider,
  model, input/output/cached token counts, an API-key label (a name you
  choose, never the secret) and a note.
- `import` command for bulk imports from CSV or JSONL. Imported rows
  are hashed on their content, so importing the same file twice adds
  nothing the second time; malformed rows are rejected one by one with
  a per-row report instead of aborting the import.
- `summary` command with totals grouped by provider, model, key label
  or all three, over a day, week, month, all recorded time, or an
  explicit `--from`/`--to` range.
- Monthly budgets, global or per provider: `budget set/list/remove` to
  manage them and `check` to compare a month's spend against them.
  `summary` and `check` exit with 0 when within budget, 1 at or above
  the 80% warning threshold, and 2 when over budget.
- `export` command that dumps the ledger to CSV or JSONL, in the same
  format `import` accepts, so exports round-trip.
- Built-in price table covering 23 models from OpenAI, Anthropic,
  Google, DeepSeek and xAI (list prices as of 2026-12-05), a `prices`
  command to inspect it, and `--prices-file` for per-model overrides.
- Models with no price are reported as *unpriced* and excluded from
  cost totals — never silently counted as $0.
- Money is computed with `Decimal` and stored as integer micro-dollars,
  so totals do not drift. Storage is a single SQLite file, everything
  is local, and the tool makes no network calls.

### Fixed

- Summary groups that mixed priced and unpriced models dropped their
  priced subtotal from both the group row and the grand total. Such a
  group now shows its priced subtotal flagged with `+ unpriced`, and
  the subtotal is included in the totals. (Found in pre-release
  testing and fixed before 0.1.0 was tagged.)
