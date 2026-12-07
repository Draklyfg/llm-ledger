"""SQLite-backed ledger storage and reporting logic.

Uses only the Python standard library. Token counts are integers, money
is integer micro-dollars, timestamps are UTC strings (see timeutil).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .pricing import PriceTable, cost_micro
from .timeutil import format_ts, parse_timestamp

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    provider      TEXT NOT NULL,
    model         TEXT NOT NULL,
    input_tokens  INTEGER NOT NULL CHECK (input_tokens >= 0),
    output_tokens INTEGER NOT NULL CHECK (output_tokens >= 0),
    cached_tokens INTEGER NOT NULL DEFAULT 0 CHECK (cached_tokens >= 0),
    key_label     TEXT NOT NULL DEFAULT '',
    note          TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT 'manual',
    row_hash      TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_entries_ts ON entries (ts);
CREATE TABLE IF NOT EXISTS budgets (
    scope       TEXT PRIMARY KEY,
    limit_micro INTEGER NOT NULL CHECK (limit_micro >= 0)
);
"""

FIELDS = [
    "timestamp", "provider", "model", "input_tokens", "output_tokens",
    "cached_tokens", "key_label", "note",
]


def default_db_path() -> Path:
    env = os.environ.get("LLM_LEDGER_DB")
    if env:
        return Path(env)
    base = os.environ.get("XDG_DATA_HOME")
    root = Path(base) if base else Path.home() / ".local" / "share"
    return root / "llm-ledger" / "ledger.db"


def _escape_field(text: str) -> str:
    """Escape the hash delimiter so field boundaries stay unambiguous.

    Without this, provider "a|b" with model "c" and provider "a" with
    model "b|c" would produce the same canonical string and the second
    row would be silently dropped as a duplicate. Fields containing
    neither character keep their previous canonical form, so hashes of
    existing rows are unchanged.
    """
    return text.replace("\\", "\\\\").replace("|", "\\|")


def row_hash(ts: str, provider: str, model: str, input_tokens: int,
             output_tokens: int, cached_tokens: int, key_label: str,
             note: str) -> str:
    canonical = "|".join(_escape_field(part) for part in [
        ts, provider.lower(), model, str(input_tokens), str(output_tokens),
        str(cached_tokens), key_label, note,
    ])
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class Entry:
    ts: datetime
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cached_tokens: int = 0
    key_label: str = ""
    note: str = ""


# Largest integer SQLite can store; bigger token counts are rejected
# with a readable error instead of an OverflowError at insert time.
MAX_SQLITE_INT = 2**63 - 1


def validate_entry(raw: dict, *, require_timestamp: bool = False) -> Entry:
    """Validate one raw mapping (from CLI flags or an import row)."""
    if not isinstance(raw, dict):
        raise ValueError(
            "row is not an object with named fields "
            "(expected timestamp, provider, model, input_tokens, ...)")
    provider = str(raw.get("provider") or "").strip()
    model = str(raw.get("model") or "").strip()
    if not provider:
        raise ValueError("missing provider")
    if not model:
        raise ValueError("missing model")

    def _tokens(name: str, required: bool) -> int:
        value = raw.get(name)
        if value is None or (isinstance(value, str) and value.strip() == ""):
            if required:
                raise ValueError(f"missing {name}")
            return 0
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError):
            raise ValueError(f"{name} is not an integer: {value!r}") from None
        if number < 0:
            raise ValueError(f"{name} must not be negative")
        if number > MAX_SQLITE_INT:
            raise ValueError(f"{name} is too large: {number}")
        return number

    input_tokens = _tokens("input_tokens", required=True)
    output_tokens = _tokens("output_tokens", required=True)
    cached_tokens = _tokens("cached_tokens", required=False)
    if cached_tokens > input_tokens:
        raise ValueError("cached_tokens exceeds input_tokens")
    if require_timestamp and not str(raw.get("timestamp") or "").strip():
        # Imported rows must carry their own timestamp. Defaulting to
        # "now" would make the content hash change on every import,
        # silently breaking the idempotency imports promise.
        raise ValueError("missing timestamp")
    ts = parse_timestamp(str(raw["timestamp"]) if raw.get("timestamp") else None)
    return Entry(
        ts=ts,
        provider=provider,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_tokens=cached_tokens,
        key_label=str(raw.get("key_label") or "").strip(),
        note=str(raw.get("note") or "").strip(),
    )


class Ledger:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # -- writing ---------------------------------------------------------
    def add_entry(self, entry: Entry, source: str = "manual") -> bool:
        """Insert one entry. Returns False when an import row is a duplicate.

        Manual entries get a random nonce in their hash so that recording
        the same call twice by hand never silently drops the second one;
        imported rows hash purely on content, which makes re-importing a
        file idempotent.
        """
        ts = format_ts(entry.ts)
        digest = row_hash(ts, entry.provider, entry.model, entry.input_tokens,
                          entry.output_tokens, entry.cached_tokens,
                          entry.key_label, entry.note)
        if source != "import":
            digest = hashlib.sha256(
                (digest + "|" + uuid.uuid4().hex).encode("utf-8")
            ).hexdigest()
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO entries"
            " (ts, provider, model, input_tokens, output_tokens,"
            "  cached_tokens, key_label, note, source, row_hash)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ts, entry.provider, entry.model, entry.input_tokens,
             entry.output_tokens, entry.cached_tokens, entry.key_label,
             entry.note, source, digest),
        )
        self.conn.commit()
        return cur.rowcount == 1

    # -- import ----------------------------------------------------------
    @dataclass
    class ImportResult:
        added: int = 0
        duplicates: int = 0
        errors: list[str] = field(default_factory=list)

    def import_rows(self, rows: list[dict]) -> "Ledger.ImportResult":
        result = Ledger.ImportResult()
        for index, raw in enumerate(rows, start=1):
            try:
                entry = validate_entry(raw, require_timestamp=True)
            except ValueError as exc:
                result.errors.append(f"row {index}: {exc}")
                continue
            if self.add_entry(entry, source="import"):
                result.added += 1
            else:
                result.duplicates += 1
        return result

    def import_file(self, path: str | Path, fmt: str) -> "Ledger.ImportResult":
        path = Path(path)
        if fmt == "csv":
            with path.open("r", encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
            return self.import_rows(rows)
        if fmt == "jsonl":
            rows: list[dict] = []
            errors: list[str] = []
            with path.open("r", encoding="utf-8-sig") as fh:
                for lineno, line in enumerate(fh, start=1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError as exc:
                        errors.append(f"row {lineno}: invalid JSON ({exc.msg})")
            result = self.import_rows(rows)
            result.errors = errors + result.errors
            return result
        raise ValueError(f"unknown import format: {fmt}")

    # -- reading ---------------------------------------------------------
    def entries_between(self, start: datetime, end: datetime) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM entries WHERE ts >= ? AND ts < ? ORDER BY ts, id",
            (format_ts(start), format_ts(end)),
        ).fetchall()

    def all_entries(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM entries ORDER BY ts, id").fetchall()

    # -- budgets ---------------------------------------------------------
    def set_budget(self, scope: str, limit_micro: int) -> None:
        self.conn.execute(
            "INSERT INTO budgets (scope, limit_micro) VALUES (?, ?)"
            " ON CONFLICT(scope) DO UPDATE SET limit_micro = excluded.limit_micro",
            (scope, limit_micro),
        )
        self.conn.commit()

    def remove_budget(self, scope: str) -> bool:
        cur = self.conn.execute("DELETE FROM budgets WHERE scope = ?", (scope,))
        self.conn.commit()
        return cur.rowcount == 1

    def list_budgets(self) -> list[tuple[str, int]]:
        rows = self.conn.execute(
            "SELECT scope, limit_micro FROM budgets ORDER BY scope"
        ).fetchall()
        return [(r["scope"], r["limit_micro"]) for r in rows]


@dataclass
class SummaryRow:
    group: str
    calls: int
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    # Priced subtotal in micro-dollars. None only when the group has no
    # priced rows at all; a group mixing priced and unpriced rows keeps
    # its priced subtotal here and sets has_unpriced.
    cost_micro: int | None
    has_unpriced: bool = False


def summarise(rows: list[sqlite3.Row], table: PriceTable, by: str):
    """Aggregate rows into (summary rows, unpriced (provider, model) pairs)."""
    groups: dict[str, SummaryRow] = {}
    unpriced: set[tuple[str, str]] = set()

    def group_key(row: sqlite3.Row) -> str:
        if by == "provider":
            return row["provider"]
        if by == "model":
            return f"{row['provider']}/{row['model']}"
        if by == "key":
            return row["key_label"] or "(no label)"
        return f"{row['provider']}/{row['model']} [{row['key_label'] or 'no label'}]"

    for row in rows:
        key = group_key(row)
        agg = groups.setdefault(key, SummaryRow(key, 0, 0, 0, 0, None))
        agg.calls += 1
        agg.input_tokens += row["input_tokens"]
        agg.output_tokens += row["output_tokens"]
        agg.cached_tokens += row["cached_tokens"]
        price = table.lookup(row["provider"], row["model"])
        if price is None:
            unpriced.add((row["provider"], row["model"]))
            agg.has_unpriced = True
        else:
            agg.cost_micro = (agg.cost_micro or 0) + cost_micro(
                row["input_tokens"], row["output_tokens"],
                row["cached_tokens"], price,
            )
    ordered = sorted(groups.values(), key=lambda r: r.group.lower())
    return ordered, sorted(unpriced)


def spend_micro(rows: list[sqlite3.Row], table: PriceTable,
                provider: str | None = None) -> tuple[int, bool]:
    """Total priced spend in micro-dollars; second value flags unpriced rows."""
    total = 0
    has_unpriced = False
    for row in rows:
        if provider is not None and row["provider"].lower() != provider.lower():
            continue
        price = table.lookup(row["provider"], row["model"])
        if price is None:
            has_unpriced = True
            continue
        total += cost_micro(row["input_tokens"], row["output_tokens"],
                            row["cached_tokens"], price)
    return total, has_unpriced


def render_export(rows: list[sqlite3.Row], fmt: str) -> str:
    if fmt == "jsonl":
        lines = []
        for row in rows:
            lines.append(json.dumps({
                "timestamp": row["ts"],
                "provider": row["provider"],
                "model": row["model"],
                "input_tokens": row["input_tokens"],
                "output_tokens": row["output_tokens"],
                "cached_tokens": row["cached_tokens"],
                "key_label": row["key_label"],
                "note": row["note"],
            }, ensure_ascii=False))
        return "\n".join(lines) + ("\n" if lines else "")
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                "timestamp": row["ts"],
                "provider": row["provider"],
                "model": row["model"],
                "input_tokens": row["input_tokens"],
                "output_tokens": row["output_tokens"],
                "cached_tokens": row["cached_tokens"],
                "key_label": row["key_label"],
                "note": row["note"],
            })
        return buf.getvalue()
    raise ValueError(f"unknown export format: {fmt}")
