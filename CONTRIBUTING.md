# Contributing

**English** | [简体中文](CONTRIBUTING.zh-CN.md)

Thanks for taking a look. This is a small project, and the process is
correspondingly light — but a few rules below are load-bearing.

## Development setup

You need Python 3.11 or newer.

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q
```

The whole suite should pass before you open a pull request. CI runs
the same tests on Python 3.11 and 3.12.

## Ground rules

- **No new runtime dependencies.** The tool is standard library only,
  and that is a feature, not an oversight. If you think a change really
  needs a third-party package, open an issue and make the case first.
- **No floats for money.** Token counts are integers; money is
  `Decimal` at the edges and integer micro-dollars in storage. A patch
  that introduces float arithmetic for costs will be sent back.
- **Imports stay idempotent.** Anything touching the import path has
  to preserve the content-hash behaviour: the same file imported twice
  changes nothing the second time.
- **Unpriced means unpriced.** A model missing from the price table is
  reported as unpriced. It must never fall through as $0.

## Code style

- Every module starts with `from __future__ import annotations` and a
  short docstring saying what the module is responsible for. Public
  functions carry type annotations.
- Keep the layering as it is: `ledger.py` owns storage and reporting
  logic, `pricing.py` owns money and the price table, `timeutil.py`
  owns timestamps, and `cli.py` is argument parsing and presentation
  only — no business logic in the CLI.
- Match the surrounding code. Plain functions over new abstractions,
  and comments where the *why* is not obvious from the code.

## Pull requests

A good PR here is:

- **One change**, with a description of what changed and why. Split
  unrelated changes into separate PRs.
- **Tests included.** Bug fixes come with a regression test that fails
  without the fix. New behaviour comes with tests that pin it down.
- **Docs kept in step.** New commands or flags update the command
  table in the README, and user-visible changes get a changelog entry.
- **Price updates sourced.** If you touch
  `llm_ledger/data/prices.json`, link the provider's pricing page in
  the PR description and bump the `as_of` date.

## Reporting bugs

Open an issue with the command you ran, what you expected, and what
happened instead. For import problems, a few sample rows (with anything
sensitive removed) are worth more than a screenshot — the per-row error
report usually points straight at the problem row.
