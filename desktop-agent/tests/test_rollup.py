"""Rollup behaviour, especially the handling of gaps.

`offline` is the load-bearing case: it means the agent was not running, so that
time is unknown. Anything that quietly merges it into a neighbouring block turns
"we don't know" into "they were working", which is the one mistake this system
must not make.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from medrad_agent import storage
from medrad_agent.config import SAMPLE_INTERVAL_SEC
from medrad_agent.rollup import OFFLINE, rollup

DAY = date(2026, 8, 10)
START = datetime(2026, 8, 10, 9, 0, tzinfo=UTC)


@pytest.fixture
def conn(tmp_path):
    connection = storage.connect(tmp_path / "agent.db")
    yield connection
    connection.close()


def add_samples(conn, app: str, count: int, *, first: datetime, title: str | None = None):
    for i in range(count):
        storage.record_sample(
            conn,
            app=app,
            title=title,
            idle=False,
            taken_at=first + timedelta(seconds=SAMPLE_INTERVAL_SEC * i),
            day=DAY,
        )


def test_contiguous_samples_become_one_block(conn):
    add_samples(conn, "code", 40, first=START)  # 40 * 15s = 10 minutes
    blocks = rollup(conn, DAY)
    assert len(blocks) == 1
    assert blocks[0]["app"] == "code"
    assert blocks[0]["minutes"] == 10
    assert blocks[0]["local_day"] == DAY


def test_app_switch_splits_blocks(conn):
    add_samples(conn, "code", 20, first=START)
    add_samples(conn, "chrome", 20, first=START + timedelta(minutes=5))
    apps = [b["app"] for b in rollup(conn, DAY)]
    assert apps == ["code", "chrome"]


def test_missing_samples_produce_an_offline_block(conn):
    add_samples(conn, "code", 20, first=START)
    # Laptop asleep for an hour, then back.
    add_samples(conn, "code", 20, first=START + timedelta(minutes=65))
    apps = [b["app"] for b in rollup(conn, DAY)]
    assert apps == ["code", OFFLINE, "code"]


def test_offline_block_is_never_absorbed_even_when_short(conn):
    add_samples(conn, "code", 20, first=START)
    # A two-minute gap is shorter than MIN_BLOCK_SEC, but must still show.
    add_samples(conn, "code", 20, first=START + timedelta(minutes=7))
    apps = [b["app"] for b in rollup(conn, DAY)]
    assert OFFLINE in apps


def test_brief_interruption_is_absorbed(conn):
    add_samples(conn, "code", 40, first=START)
    add_samples(conn, "slack", 2, first=START + timedelta(minutes=10))  # 30 seconds
    add_samples(conn, "code", 40, first=START + timedelta(minutes=10, seconds=30))
    apps = [b["app"] for b in rollup(conn, DAY)]
    assert "slack" not in apps
    assert apps == ["code"]


def test_titles_are_collected_without_duplicates(conn):
    add_samples(conn, "code", 10, first=START, title="tracker.py")
    add_samples(conn, "code", 10, first=START + timedelta(minutes=2, seconds=30), title="tracker.py")
    blocks = rollup(conn, DAY)
    assert blocks[0]["titles"] == ["tracker.py"]


def test_other_days_are_not_included(conn):
    add_samples(conn, "code", 20, first=START)
    storage.record_sample(
        conn, app="code", title=None, idle=False,
        taken_at=START + timedelta(days=1), day=date(2026, 8, 11),
    )
    assert all(b["local_day"] == DAY for b in rollup(conn, DAY))


def test_empty_day_returns_nothing(conn):
    assert rollup(conn, DAY) == []
