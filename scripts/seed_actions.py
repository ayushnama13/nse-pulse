"""Load corporate actions (dividends, splits, bonuses, demergers, rights, buybacks) for every NSE equity.

One bulk call to /api/corporates-corporateActions per half year (no symbol filter returns all
symbols). Before storing:
  - companies that changed symbol get today's, here and in the stored prices;
  - splits, bonuses and demergers are checked against the stored prices (preprocess/action_check.py);
  - events missing from NSE's list are added from config/missing_actions.csv;
  - dividends given as a percentage of face value ("Div-145%") get their rupee amount.
The result replaces `corporate_actions` for the period (price adjustment) and updates
`fd_corporate_actions` (company pages; only symbols already in `companies`).

Usage: seed_actions.py [--from 2005-01-01] [--report jumps.csv] [--dry-run]
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.fundamentals import db as fdb  # noqa: E402
from src.preprocess import _panel, action_check  # noqa: E402
from src.scrapers.action_parse import parse_terms  # noqa: E402
from src.scrapers.corp_actions import _classify, _parse_dt  # noqa: E402
from src.storage import symbol_history as sh  # noqa: E402
from src.storage.database import get_engine, init_db  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"}
URL = ("https://www.nseindia.com/api/corporates-corporateActions"
       "?index=equities&from_date={:%d-%m-%Y}&to_date={:%d-%m-%Y}")

# Splits, bonuses and demergers that NSE's list leaves out (most of 2005, and ETF splits). Built
# from price jumps, cross-checked with Yahoo's split history. New jumps are listed by --report.
MISSING = Path(__file__).resolve().parents[1] / "config" / "missing_actions.csv"


def fetch(start: date, end: date) -> list[dict]:
    s = requests.Session()
    s.headers.update(UA)
    s.get("https://www.nseindia.com/", timeout=30)
    items: list[dict] = []
    while start <= end:
        stop = min(end, date(start.year, 6, 30) if start.month < 7 else date(start.year, 12, 31))
        r = s.get(URL.format(start, stop), timeout=60,
                  headers={"Referer": "https://www.nseindia.com/companies-listing/corporate-filings-actions",
                           "Accept": "application/json"})
        r.raise_for_status()
        items += r.json()
        start = stop + timedelta(days=1)
        time.sleep(0.5)
    return items


def to_events(items: list[dict], listed: set[str]) -> tuple[dict[str, list[dict]], dict[str, float]]:
    """Events by today's symbol, and each symbol's current face value."""
    smap = sh.SymbolMap(sh.load_changes())
    events: dict[str, dict[tuple, dict]] = defaultdict(dict)
    face: dict[str, float] = {}
    face_on: dict[str, date] = {}
    # NSE returns rows in no fixed order. Longest wording first, so that "Dividend - Re 1" is
    # recognised as part of "Interim Dividend - Re 1" instead of being counted a second time.
    for it in sorted(items, key=lambda i: (-len(i.get("subject") or ""), i.get("subject") or "",
                                           i.get("exDate") or "", i.get("symbol") or "", str(i.get("faceVal")),
                                           str(i.get("recDate")))):
        ex = _parse_dt(it.get("exDate"))
        sym = (it.get("symbol") or "").strip().upper()
        text = " ".join((it.get("subject") or "").split())
        if ex is None or not sym:
            continue
        if sym not in listed:
            sym = smap.current(sym, ex)
        try:
            if ex >= face_on.get(sym, ex):
                face[sym], face_on[sym] = float(it.get("faceVal")), ex
        except (TypeError, ValueError):
            pass
        key = (_classify(text), ex)
        old = events[sym].get(key)
        if old is None:
            events[sym][key] = {"symbol": sym, "action_type": key[0], "description": text, "ex_date": ex,
                                "record_date": _parse_dt(it.get("recDate"))}
        elif text.lower() not in old["description"].lower():
            old["description"] += f" + {text}"  # e.g. an interim and a special dividend together
    with open(MISSING, newline="") as f:
        for r in csv.DictReader(f):
            day = date.fromisoformat(r["ex_date"])
            events[r["symbol"]][(r["action_type"], day, "reviewed")] = {
                "symbol": r["symbol"], "action_type": r["action_type"], "ex_date": day, "record_date": None,
                "description": f"{r['description']} (not in NSE's list; {r['source']})", "reviewed": True}
    return {s: list(v.values()) for s, v in events.items()}, face


def add_rupee_amounts(events: list[dict], face: float | None) -> None:
    """Walk back from today's face value, undoing each split, to price "Div-145%"."""
    for e in sorted(events, key=lambda e: e["ex_date"], reverse=True):
        t = parse_terms(e["description"], e["action_type"])
        if t.split != 1.0 and e["action_type"] != "UNCONFIRMED":
            face = t.face_before or (face * t.split if face else None)
        if t.dividend_pct and not t.dividend and face:
            e["description"] += f" (= Rs {t.dividend_pct * face / 100:.4g} per share)"


def merge_same_day(events: list[dict]) -> list[dict]:
    """The table holds one row per type and day; corrected dates can bring two together."""
    out: dict[tuple, dict] = {}
    for e in events:
        key = (e["action_type"], e["ex_date"])
        if key not in out:
            out[key] = e
        elif parse_terms(e["description"], key[0]) != parse_terms(out[key]["description"], key[0]):
            out[key]["description"] += f" + {e['description']}"
    return list(out.values())


def clean(events: dict[str, list[dict]], face: dict[str, float]) -> tuple[list[dict], list[dict]]:
    """Check all events against stored prices. Returns (rows, unexplained price jumps)."""
    prices = _panel.load("bhavcopy_eod", "symbol", ["open", "close"])
    bounds = prices.bounds
    rows, jumps = [], []
    where = {n: i for i, n in enumerate(prices.names)}
    for sym in sorted(set(events) | set(where)):
        mine = events.get(sym, [])
        if sym in where:
            part = slice(bounds[where[sym]], bounds[where[sym] + 1])
            mine, odd = action_check.check(mine, prices.day[part], prices.values["open"][part],
                                           prices.values["close"][part])
            jumps += [{"symbol": sym, **j} for j in odd]
        add_rupee_amounts(mine, face.get(sym))
        rows += merge_same_day(mine)
    return rows, jumps


def store(rows: list[dict], start: date, end: date) -> None:
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S.%f")
    con = get_engine().raw_connection()
    try:
        con.execute("DELETE FROM corporate_actions WHERE ex_date BETWEEN ? AND ?", (start.isoformat(), end.isoformat()))
        con.executemany(
            "INSERT OR REPLACE INTO corporate_actions (symbol, action_type, description, ex_date, record_date, created_at)"
            " VALUES (?,?,?,?,?,?)",
            [(r["symbol"], r["action_type"], r["description"][:1000] or None, r["ex_date"].isoformat(),
              r["record_date"].isoformat() if r["record_date"] else None, now) for r in rows])
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    known = {r["symbol"] for r in fdb.fetch_all("SELECT symbol FROM companies")}
    fdb.upsert("fd_corporate_actions", [{k2: r[k] for k, k2 in (("symbol", "symbol"), ("action_type", "action_type"),
                                                               ("ex_date", "ex_date"), ("description", "details"))}
                                        for r in rows if r["symbol"] in known and r["action_type"] != "UNCONFIRMED"],
               conflict_cols=["symbol", "action_type", "ex_date"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="start", type=date.fromisoformat, default=date(2005, 1, 1))
    ap.add_argument("--report", help="write price jumps that no event explains to this CSV")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    init_db()
    if not args.dry_run:
        print("price rows moved to new symbols:", sh.refresh())
    end = date.today() + timedelta(days=90)
    items = fetch(args.start, end)
    if len(items) < 100:
        raise SystemExit(f"only {len(items)} actions returned; leaving the stored ones alone")
    con = get_engine().raw_connection()
    listed = {r[0] for r in con.execute("SELECT DISTINCT symbol FROM bhavcopy_eod WHERE date >= "
                                        "date((SELECT max(date) FROM bhavcopy_eod), '-120 days')")}
    con.close()
    events, face = to_events(items, listed)
    rows, jumps = clean(events, face)
    print(f"{len(items)} actions read, {len(rows)} rows: {dict(Counter(r['action_type'] for r in rows))}")
    print("ex-dates corrected:", sum("ex-date corrected" in r["description"] for r in rows),
          "| price jumps no event explains:", len(jumps))
    if args.report:
        with open(args.report, "w", newline="") as f:
            w = csv.DictWriter(f, ["symbol", "ex_date", "ratio", "gap_days", "before", "at_open", "at_close", "open", "close"])
            w.writeheader()
            w.writerows(jumps)
    if not args.dry_run:
        store([r for r in rows if r["ex_date"] >= args.start], args.start, end)


if __name__ == "__main__":
    main()
