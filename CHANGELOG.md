# Changelog

**English** | [简体中文](CHANGELOG.zh-CN.md)

All notable changes to this project are documented in this file. The
format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic
Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.1] - 2026-12-07

### Fixed

- Imports no longer crash on JSONL lines that are valid JSON but not
  objects (`42`, `"text"`, `[1, 2]`, `null`): they are rejected with a
  per-row report like any other malformed row, and the valid rows in
  the same file are still imported.
- Imported rows without a timestamp are now rejected per row instead
  of being stamped with the current time. The old behaviour silently
  broke the "re-importing the same file adds nothing" promise: the
  row's content hash changed on every import, so the same file
  imported twice added the row twice. (The `add` command still
  defaults to now, as documented.)
- The import dedupe hash could collide for distinct rows whose fields
  contained `|` in different places (for example provider `a|b` with
  model `c` versus provider `a` with model `b|c`), silently dropping
  the second row as a "duplicate". Fields are now escaped before
  hashing; hashes of rows whose fields contain neither `|` nor `\`
  are unchanged.
- JSONL imports now tolerate a UTF-8 BOM, like CSV imports already
  did, instead of rejecting the first row.
- Budget amounts are validated as plain decimal notation. `NaN`,
  `Infinity`, `1e3`, `1,000` and other non-plain input used to crash
  with a `decimal.InvalidOperation` traceback; it now gets a readable
  error and exit code 2, and amounts too large to store are rejected
  the same way.
- Malformed price override files (a model missing `input` or
  `output`, a non-numeric or negative price, a wrong-shaped document)
  now fail with a readable error naming the model and field, instead
  of a `KeyError` / `AttributeError` traceback.
- A corrupt or otherwise unreadable SQLite database file now reports
  a clean error with exit code 2 instead of a traceback.
- Token counts beyond the range SQLite can store are rejected during
  validation with a readable message, instead of failing at insert
  time with an `OverflowError` traceback.
- Provider budget scopes are matched case-insensitively, as spend
  reporting already did: setting `OpenAI` and then `openai` updates
  one budget instead of creating two, and removing works with either
  spelling. The scope name `global` is reserved and can no longer be
  used as a provider name.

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
