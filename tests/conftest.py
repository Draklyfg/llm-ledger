import pytest

from llm_ledger.ledger import Ledger
from llm_ledger.pricing import load_price_table


@pytest.fixture()
def ledger(tmp_path):
    led = Ledger(tmp_path / "test.db")
    yield led
    led.close()


@pytest.fixture()
def table():
    return load_price_table()


def current_month_ts(day: int = 15) -> str:
    """A timestamp inside the current UTC month, for budget tests."""
    from llm_ledger.timeutil import now_utc

    now = now_utc()
    return f"{now.year:04d}-{now.month:02d}-{day:02d}T10:00:00Z"
