"""Decide how much price history a run has to read, so memory stays flat as history grows.

Most companies only need a recent window: enough rows to warm up the indicators, of which
the last few weeks are written. A company's whole history is read when it has changed (a new
split or dividend rescales all of it, or rows are missing), or when it trades so rarely that
the window is too short. Those companies are handled in groups of limited size.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

import pandas as pd
from loguru import logger

from . import _panel

WINDOW_DAYS = 900        # read this far back ...
WRITE_DAYS = 60          # ... and write this much
WARM_UP_ROWS = 400       # rows needed before the first one written
MAX_ROWS = 1_500_000     # rows held in memory at once, about 1.5 GB at the peak

_STATE = """CREATE TABLE IF NOT EXISTS price_adjust_state(
    symbol TEXT PRIMARY KEY, actions TEXT NOT NULL)"""


@dataclass
class Scope:
    symbols: list[str]
    since: Optional[str] = None
    write_from: Optional[str] = None


def _action_keys(actions: pd.DataFrame, last: str) -> dict[str, str]:
    """A fingerprint of each symbol's actions up to the last stored day."""
    lines = defaultdict(list)
    for ev in actions.itertuples(index=False):
        if str(ev.ex_date) <= last:
            lines[ev.symbol].append(f"{ev.ex_date}|{ev.action_type}|{ev.description}")
    return {s: hashlib.md5("\n".join(sorted(v)).encode()).hexdigest() for s, v in lines.items()}


def _counts(con, table: str, before: str) -> dict[str, int]:
    return dict(con.execute(f"SELECT symbol, count(*) FROM {table} WHERE date < ? GROUP BY symbol", (before,)))


def _groups(rows: dict[str, int]) -> list[list[str]]:
    groups, size = [], MAX_ROWS + 1
    for symbol in sorted(rows):
        if size + rows[symbol] > MAX_ROWS:
            groups.append([])
            size = 0
        groups[-1].append(symbol)
        size += rows[symbol]
    return groups


def plan(actions: pd.DataFrame, full: bool = False) -> tuple[list[Scope], dict[str, str]]:
    """The scopes to process, and the action fingerprints to pass to `done` afterwards."""
    with _panel._raw_connection() as con:
        con.execute(_STATE)
        con.commit()
        last = con.execute("SELECT max(date) FROM bhavcopy_eod").fetchone()[0]
        if last is None:
            return [], {}
        since = (date.fromisoformat(last) - timedelta(days=WINDOW_DAYS)).isoformat()
        write_from = (date.fromisoformat(last) - timedelta(days=WRITE_DAYS)).isoformat()
        total = dict(con.execute("SELECT symbol, count(*) FROM bhavcopy_eod GROUP BY symbol"))
        settled = _counts(con, "bhavcopy_eod", write_from)
        older = _counts(con, "bhavcopy_eod", since)
        adjusted = _counts(con, "equity_adjusted_eod", write_from)
        featured = _counts(con, "equity_features_eod", write_from)
        known = dict(con.execute("SELECT symbol, actions FROM price_adjust_state"))
    keys = _action_keys(actions, last)

    whole, recent = {}, []
    for symbol, n in total.items():
        old = settled.get(symbol, 0)
        cut = older.get(symbol, 0)
        if (full
                or keys.get(symbol, "") != known.get(symbol, "")
                or adjusted.get(symbol, 0) != old
                or featured.get(symbol, 0) != (old if n > 1 else 0)
                or (cut and old - cut < WARM_UP_ROWS)):
            whole[symbol] = n
        else:
            recent.append(symbol)
    scopes = [Scope(g) for g in _groups(whole)]
    if recent:
        scopes.append(Scope(sorted(recent), since, write_from))
    logger.info("price history: {} symbols in full ({} groups), {} from {}", len(whole),
                len(scopes) - bool(recent), len(recent), since)
    return scopes, {s: keys.get(s, "") for s in total}


def done(keys: dict[str, str]) -> None:
    with _panel._raw_connection() as con:
        con.executemany("INSERT INTO price_adjust_state VALUES (?,?) "
                        "ON CONFLICT(symbol) DO UPDATE SET actions=excluded.actions "
                        "WHERE actions<>excluded.actions", keys.items())
        con.commit()
