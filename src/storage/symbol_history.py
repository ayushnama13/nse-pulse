"""One continuous history per listed company, across changes of its trading symbol.

NSE files old prices under the symbol of the day (INFOSYSTCH, now INFY). `symbol_history`
records which symbol was used until when, so old rows can be stored under today's symbol.
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date, datetime
from typing import Iterable

import requests
from loguru import logger

from .database import get_engine

URL = "https://nsearchives.nseindia.com/content/equities/symbolchange.csv"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"}
_DDL = """CREATE TABLE IF NOT EXISTS symbol_history(
    old_symbol TEXT NOT NULL, symbol TEXT NOT NULL,
    until DATE NOT NULL,      -- first day the new symbol was used
    source TEXT NOT NULL,     -- nse | isin | price
    PRIMARY KEY (old_symbol, until))"""
# Raw prices are renamed. Derived rows under the old symbol are dropped and calculated again,
# because indicators have to run across the change.
_DERIVED = ("equity_adjusted_eod", "equity_features_eod")

Change = tuple[str, str, date]  # old symbol, new symbol, first day of the new one


def parse(text: str) -> list[Change]:
    out = []
    for row in csv.reader(io.StringIO(text)):
        try:
            old, new = row[1].strip().upper(), row[2].strip().upper()
            day = datetime.strptime(row[3].strip(), "%d-%b-%Y").date()
        except (IndexError, ValueError):
            continue  # header or a malformed line
        if old and new and old != new:
            out.append((old, new, day))
    return out


class SymbolMap:
    """Answers "whose row is this?" for a symbol as printed in the file of a given day."""

    def __init__(self, changes: Iterable[Change]):
        self._by_old: dict[str, list[tuple[date, str]]] = defaultdict(list)
        for old, new, day in changes:
            self._by_old[old].append((day, new))
        for v in self._by_old.values():
            v.sort()

    def current(self, symbol: str, day: date) -> str:
        """The symbol used today by the company that traded as `symbol` on `day`."""
        seen = {symbol}
        while True:
            step = next(((d, n) for d, n in self._by_old.get(symbol, ()) if d > day), None)
            if step is None or step[1] in seen:
                return symbol
            day, symbol = step
            # Several changes can share a day, so the next step may start on it too.
            day = date.fromordinal(day.toordinal() - 1)
            seen.add(symbol)


def save(changes: Iterable[Change], source: str) -> None:
    con = get_engine().raw_connection()
    try:
        con.execute(_DDL)
        con.executemany("INSERT OR IGNORE INTO symbol_history VALUES (?,?,?,?)",
                        [(o, n, d.isoformat(), source) for o, n, d in changes])
        con.commit()
    finally:
        con.close()


def load_changes() -> list[Change]:
    con = get_engine().raw_connection()
    try:
        con.execute(_DDL)
        return [(o, n, date.fromisoformat(d)) for o, n, d in
                con.execute("SELECT old_symbol, symbol, until FROM symbol_history")]
    finally:
        con.close()


def apply_to_prices(changes: Iterable[Change]) -> int:
    """Move stored prices from old symbols to today's. Returns raw rows moved."""
    changes = list(changes)
    smap = SymbolMap(changes)
    olds = sorted({c[0] for c in changes})
    con = get_engine().raw_connection()
    moved = 0
    try:
        marks = ",".join("?" * len(olds))
        rows = con.execute(f"SELECT rowid, date, symbol FROM bhavcopy_eod WHERE symbol IN ({marks})", olds).fetchall()
        todo = [(new, rowid, d, sym) for rowid, d, sym in rows
                if (new := smap.current(sym, date.fromisoformat(d))) != sym]
        for new, rowid, d, sym in todo:
            # IGNORE: if both symbols traded that day, the current one's row is kept.
            moved += con.execute("UPDATE OR IGNORE bhavcopy_eod SET symbol=? WHERE rowid=?", (new, rowid)).rowcount
            for table in _DERIVED:
                con.execute(f"DELETE FROM {table} WHERE date=? AND symbol=?", (d, sym))
            con.execute("UPDATE OR IGNORE anomaly_flags SET symbol=? WHERE date=? AND symbol=?", (new, d, sym))
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    if moved:
        logger.info("symbol changes: {} price rows moved to today's symbols", moved)
    return moved


def refresh() -> int:
    """Pick up NSE's latest symbol changes. Run before the daily calculations."""
    r = requests.get(URL, headers=UA, timeout=30)
    r.raise_for_status()
    changes = [c for c in parse(r.text) if c[2] <= date.today()]
    new = set(changes) - set(load_changes())
    if not new:
        return 0
    save(new, "nse")
    return apply_to_prices(load_changes())
