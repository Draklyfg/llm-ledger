"""Timestamp parsing and period boundaries.

All timestamps are stored in UTC, formatted as ``YYYY-MM-DDTHH:MM:SSZ``.
Parsing accepts ISO 8601 strings with or without an offset, plain dates,
and a space instead of the ``T`` separator. Naive values are assumed UTC.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

STORE_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def parse_timestamp(value: str | None) -> datetime:
    """Parse a user-supplied timestamp into an aware UTC datetime."""
    if value is None or value.strip() == "":
        return now_utc()
    text = value.strip()
    # Date only -> start of that day in UTC.
    try:
        d = date.fromisoformat(text)
        return datetime.combine(d, time.min, tzinfo=timezone.utc)
    except ValueError:
        pass
    candidate = text.replace(" ", "T", 1) if "T" not in text else text
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError(f"unparseable timestamp: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0)


def format_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(STORE_FORMAT)


def period_bounds(period: str, ref: datetime | None = None) -> tuple[datetime, datetime]:
    """Return [start, end) UTC bounds for the current day/week/month."""
    ref = (ref or now_utc()).astimezone(timezone.utc)
    day_start = datetime.combine(ref.date(), time.min, tzinfo=timezone.utc)
    if period == "day":
        return day_start, day_start + timedelta(days=1)
    if period == "week":
        monday = day_start - timedelta(days=ref.weekday())
        return monday, monday + timedelta(days=7)
    if period == "month":
        first = day_start.replace(day=1)
        if first.month == 12:
            nxt = first.replace(year=first.year + 1, month=1)
        else:
            nxt = first.replace(month=first.month + 1)
        return first, nxt
    raise ValueError(f"unknown period: {period}")


def month_bounds(month: str, ref: datetime | None = None) -> tuple[datetime, datetime]:
    """Bounds for a ``YYYY-MM`` month string, or the current month."""
    if month:
        year, mon = (int(p) for p in month.split("-", 1))
        first = datetime(year, mon, 1, tzinfo=timezone.utc)
    else:
        ref = (ref or now_utc()).astimezone(timezone.utc)
        first = datetime(ref.year, ref.month, 1, tzinfo=timezone.utc)
    if first.month == 12:
        nxt = first.replace(year=first.year + 1, month=1)
    else:
        nxt = first.replace(month=first.month + 1)
    return first, nxt
