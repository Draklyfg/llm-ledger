# Example: a week of usage, end to end

**English** | [简体中文](README.zh-CN.md)

`sample-import.csv` in this folder is a week of made-up API usage:
eight calls across six providers, under two key labels (`work`,
`side-project`, plus a couple of `personal` ones). One row —
`mistral/mistral-large` — deliberately uses a model that is not in
the built-in price table, so you can see how unpriced usage shows up
in the reports.

The session below was run against a throwaway ledger in this folder.
Output is copied from a real run, not written by hand.

## Import

```console
$ llm-ledger --db demo.db import sample-import.csv
imported 8 new row(s), 0 duplicate(s) skipped, 0 rejected
```

## Summary

```console
$ llm-ledger --db demo.db summary --period month --by provider
period: 2026-12-01T00:00:00Z .. 2027-01-01T00:00:00Z  (prices as of 2026-12-05)
group                                           calls        input       output       cached               cost
---------------------------------------------------------------------------------------------------------------
anthropic                                           2       484400        82950       120000            $1.2714
deepseek                                            1      1250000       310000       900000            $0.2534
google                                              1       540800        96300            0            $0.4030
mistral                                             1        76400        19800            0           unpriced
openai                                              2      2392340       522110      1560000            $1.3090
xai                                                 1        45200        12800            0            $0.3276
---------------------------------------------------------------------------------------------------------------
TOTAL (priced rows)                                 8      4789140      1043960      2580000 $3.5644 + unpriced rows

unpriced models (no price in table, excluded from cost totals):
  mistral/mistral-large
```

The priced rows total $3.5644. The mistral row counts towards the
call and token totals but is listed as `unpriced` and named below the
table — it is excluded from the money total instead of being silently
counted as $0, so treat the total as a lower bound on real spend.

## Budget check

Set a global monthly budget of $4 and check December against it:

```console
$ llm-ledger --db demo.db budget set --global --amount 4
budget set: global monthly limit $4.0000

$ llm-ledger --db demo.db check
month: 2026-12
budget global: $3.5644 of $4.0000 (89.1%) - WARNING (some rows unpriced, spend is a lower bound)

$ echo $?
1
```

At 89.1% the month is past the 80% warning threshold, so `check`
exits 1. Comfortably inside budget it exits 0, over budget 2 — which
makes it usable as a cron job or a CI gate that nags you before the
bill does.

## Importing the same file again changes nothing

```console
$ llm-ledger --db demo.db import sample-import.csv
imported 0 new row(s), 8 duplicate(s) skipped, 0 rejected
```

Imported rows are hashed on their content, so re-running an import —
an overlapping nightly job, a file you already fed in last week — is
safe.
