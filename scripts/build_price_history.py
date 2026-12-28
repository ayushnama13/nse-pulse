#!/usr/bin/env python3
"""Turn the files saved by fetch_price_history.py into price history for today's companies.

Steps, in order (all can be repeated safely):
  parse    raw files -> one Parquet file per year in data/history_raw/parsed
  link     match every old symbol to the company listed today; writes nothing but a report
  load     store prices and delivery under today's symbols
  indices  store index levels, from the daily files and, before those begin, niftyindices.com

Companies that are no longer listed are left out, except those absorbed by a listed company
(config/merged_companies.yaml), which keep their own symbol: their prices are never joined to
the buyer's, whose own history is already continuous.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import sqlite3
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.scrapers.delivery_archives import parse_mto  # noqa: E402
from src.storage import symbol_history as sh  # noqa: E402

RAW = ROOT / "data" / "history_raw"
PARSED = RAW / "parsed"
DB = ROOT / "data" / "nse.db"
SERIES = {"EQ", "BE", "BZ", "SM"}  # the same share series the daily loader keeps
LIVE_DAYS = 120                    # traded this recently, or on NSE's list: still listed
GAP_DAYS = 21                      # a renamed share resumes trading within this many days
RELIST_DAYS = 180                  # after a longer break with a new ISIN, it is a different share
PRICE_COLS = {"OPEN": "open", "HIGH": "high", "LOW": "low", "CLOSE": "close", "LAST": "last",
              "PREVCLOSE": "prev_close", "TOTTRDQTY": "volume", "TOTTRDVAL": "turnover", "TOTALTRADES": "trades"}


# ---------------------------------------------------------------- parse
def _parse_day(path: Path) -> pd.DataFrame:
    day = datetime.strptime(path.stem, "%Y%m%d").date()
    with zipfile.ZipFile(path) as z:
        df = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), encoding="latin1", skipinitialspace=True,
                         keep_default_na=False, na_values=["", "-"])
    df.columns = [c.strip().upper() for c in df.columns]
    df["symbol"] = df["SYMBOL"].astype(str).str.strip().str.upper()
    df["series"] = df["SERIES"].astype(str).str.strip().str.upper()
    df = df[df["series"].isin(SERIES)]
    out = df[["symbol", "series"]].copy()
    for src, dst in PRICE_COLS.items():
        out[dst] = pd.to_numeric(df[src], errors="coerce") if src in df else np.nan
    out["isin"] = df["ISIN"].astype(str).str.strip() if "ISIN" in df else None
    out.insert(0, "date", day.isoformat())
    out = out.dropna(subset=["open", "high", "low", "close"])
    out = out[out["close"] > 0]
    mto = RAW / "delivery" / f"{path.stem}.gz"
    rows = parse_mto(gzip.decompress(mto.read_bytes())) if mto.exists() else []
    if rows and rows[0]["date"] == day.isoformat():
        d = pd.DataFrame(rows).rename(columns={"delivery_qty": "delivery_volume"})
        d = d[["symbol", "series", "delivery_volume", "delivery_pct"]].drop_duplicates(["symbol", "series"])
        out = out.merge(d, on=["symbol", "series"], how="left")
    else:
        out["delivery_volume"] = out["delivery_pct"] = np.nan
    return out


def _parse_year(year: int) -> str:
    files = sorted((RAW / "shares").glob(f"{year}*.zip"))
    if not files:
        return f"{year}: no files"
    days, bad = [], []
    for f in files:
        try:
            days.append(_parse_day(f))
        except Exception as e:
            bad.append(f"{f.name} {type(e).__name__}: {e}")
    df = pd.concat(days, ignore_index=True)
    tmp = PARSED / f"{year}.part"
    df.to_parquet(tmp, index=False)
    tmp.replace(PARSED / f"{year}.parquet")
    return (f"{year}: {len(days)} days, {len(df)} rows, delivery on "
            f"{df['delivery_volume'].notna().mean():.1%}" + (f", UNREADABLE {bad}" if bad else ""))


def parse(years: list[int]) -> None:
    PARSED.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(3) as pool:
        for line in pool.map(_parse_year, years):
            print(line, flush=True)


# ---------------------------------------------------------------- link
def _config(section: str) -> dict[str, str]:
    return yaml.safe_load((ROOT / "config" / "merged_companies.yaml").read_text())[section]


def _listed_today() -> tuple[set[str], dict[str, str]]:
    """Symbols listed today, and symbol by ISIN."""
    import requests
    listed, by_isin = set(), {}
    for url, sym, isin in (
            ("https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv", "SYMBOL", "ISIN NUMBER"),
            ("https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv", "SYMBOL", "ISIN_NUMBER"),
            ("https://nsearchives.nseindia.com/content/equities/eq_etfseclist.csv", "Symbol", "ISINNumber")):
        r = requests.get(url, headers=sh.UA, timeout=30)
        r.raise_for_status()
        for row in csv.DictReader(io.StringIO(r.content.decode("latin1"))):
            row = {(k or "").strip(): (v or "").strip() for k, v in row.items() if isinstance(v, str)}
            if row.get(sym):
                listed.add(row[sym].upper())
                by_isin[row.get(isin, "")] = row[sym].upper()
    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as con:
        recent = {r[0] for r in con.execute(
            "SELECT DISTINCT symbol FROM bhavcopy_eod WHERE date >= date((SELECT max(date) FROM bhavcopy_eod), ?)",
            (f"-{LIVE_DAYS} days",))}
    return listed | recent, by_isin


def _runs(parsed: list[Path]) -> pd.DataFrame:
    """One line per symbol as printed: when it traded, first and last price, ISINs, turnover."""
    parts = []
    for f in parsed:
        df = pd.read_parquet(f, columns=["date", "symbol", "close", "prev_close", "turnover", "isin"])
        parts.append(_summary(df))
    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as con:
        begin = max(pd.read_parquet(parsed[-1], columns=["date"])["date"])
        df = pd.read_sql_query("SELECT date, symbol, close, prev_close, turnover, NULL AS isin "
                               "FROM bhavcopy_eod WHERE date > ?", con, params=(begin,))
    parts.append(_summary(df))
    allp = pd.concat(parts).sort_values(["symbol", "first"])
    return allp.groupby("symbol").agg(
        first=("first", "first"), last=("last", "last"), first_prev=("first_prev", "first"),
        last_close=("last_close", "last"), days=("days", "sum"), turnover=("turnover", "sum"),
        isins=("isins", lambda s: set().union(*s)))


def _summary(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["symbol", "date"], kind="stable")
    g = df.groupby("symbol")
    out = g.agg(first=("date", "first"), last=("date", "last"), first_prev=("prev_close", "first"),
                last_close=("close", "last"), days=("date", "nunique"), turnover=("turnover", "sum"))
    out["isins"] = g["isin"].agg(lambda s: {i for i in s.unique() if isinstance(i, str) and len(i) == 12})
    return out.reset_index()


def _issuer(isin: str) -> str | None:
    """Company part of an equity-share ISIN; it survives splits, which change the rest."""
    return isin[:7] if isin.startswith("INE") and isin[7:9] == "01" else None


def link(runs: pd.DataFrame, listed: set[str], by_isin: dict[str, str]) -> tuple[list[tuple], pd.DataFrame]:
    """Find symbol changes that NSE's list leaves out. Returns (changes with source, unmatched).

    A company that came back after insolvency can keep its registration while the old shares
    were cancelled (DHFL, now Piramal Finance). Those are not joined.
    """
    import requests
    r = requests.get(sh.URL, headers=sh.UA, timeout=30)
    r.raise_for_status()
    changes = [(*c, "nse") for c in sh.parse(r.content.decode("latin1")) if c[2] <= date.today()]
    changes += [(old, new, date.fromisoformat(runs.loc[new, "first"]), "manual")
                for old, new in _config("joined").items() if old in runs.index and new in runs.index]
    unrelated = _config("unrelated")
    isin_of = {sym: isin for isin, sym in by_isin.items()}
    issuers: dict[str, set[str]] = {}
    for isin, sym in by_isin.items():
        if _issuer(isin):
            issuers.setdefault(_issuer(isin), set()).add(sym)
    first_by_day = runs.reset_index().groupby("first")["symbol"].agg(list).to_dict()
    days = np.array(sorted(first_by_day))

    while True:
        smap = sh.SymbolMap(c[:3] for c in changes)
        found = []
        for row in runs.itertuples():
            last = date.fromisoformat(row.last)
            now = smap.current(row.Index, last)
            if now in listed or now in unrelated:
                continue
            # Follow the chain to its last known symbol, and continue from where that ended.
            tail = runs.loc[now if now in runs.index else row.Index]
            end = max(tail["last"], row.last)
            target = source = until = None
            ids = {_issuer(i) for i in tail["isins"]} - {None}
            same_issuer = set().union(*(issuers.get(i, set()) for i in ids)) if ids else set()
            same_issuer = {s for s in same_issuer if s in runs.index and runs.loc[s, "last"] > end}
            if len(same_issuer) == 1:
                target, source = same_issuer.pop(), "isin"
                gap = (date.fromisoformat(runs.loc[target, "first"]) - date.fromisoformat(end)).days
                if gap > RELIST_DAYS and isin_of.get(target) not in tail["isins"]:
                    continue
                until = max(date.fromisoformat(end) + pd.Timedelta(days=1).to_pytimedelta(),
                            min(date.fromisoformat(runs.loc[target, "first"]), date.max))
            if target is None:
                limit = (date.fromisoformat(end) + pd.Timedelta(days=GAP_DAYS).to_pytimedelta()).isoformat()
                hits = [s for d in days[(days > end) & (days <= limit)] for s in first_by_day[d]
                        if s != now and abs(runs.loc[s, "first_prev"] - tail["last_close"]) < 0.006]
                if len(hits) == 1:
                    target, source = hits[0], "price"
                    until = date.fromisoformat(runs.loc[target, "first"])
            if target and (now, target, until, source) not in changes:
                found.append((now, target, until, source))
        found = sorted(set(found))
        if not found:
            break
        changes += found
    smap = sh.SymbolMap(c[:3] for c in changes)
    now = [smap.current(s, date.fromisoformat(l)) for s, l in zip(runs.index, runs["last"])]
    left = runs[[n not in listed for n in now]].copy()
    return changes, left


# ---------------------------------------------------------------- load
def _rename(df: pd.DataFrame, smap: sh.SymbolMap, changed: set[str]) -> pd.Series:
    """Today's symbol for each row; only symbols that ever changed need the slow lookup."""
    out = df["symbol"].copy()
    rows = df["symbol"].isin(changed)
    pairs = df.loc[rows, ["symbol", "date"]]
    out[rows] = [smap.current(s, date.fromisoformat(d)) for s, d in zip(pairs["symbol"], pairs["date"])]
    return out


def load(years: list[int], listed: set[str]) -> None:
    changes = sh.load_changes()
    smap, changed = sh.SymbolMap(changes), {c[0] for c in changes}
    keep = listed | set(_config("merged"))
    cols = ["date", "symbol", "series", "open", "high", "low", "close", "last", "prev_close", "volume",
            "turnover", "delivery_volume", "delivery_pct", "trades"]
    con = sqlite3.connect(DB, timeout=60)
    con.execute("PRAGMA synchronous=NORMAL")
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S.%f")
    sql = (f"INSERT OR IGNORE INTO bhavcopy_eod ({','.join(cols)}, created_at) "
           f"VALUES ({','.join('?' * (len(cols) + 1))})")
    for year in years:
        df = pd.read_parquet(PARSED / f"{year}.parquet")
        read = len(df)
        df["symbol"] = _rename(df, smap, changed)
        df = df[df["symbol"].isin(keep)]
        # A share can appear in two series on one day; the busier one is the real market.
        df = df.sort_values(["date", "symbol", "turnover"]).drop_duplicates(["date", "symbol"], keep="last")
        for c in ("volume", "delivery_volume", "trades"):
            df[c] = df[c].astype("Int64")
        data = df[cols].astype(object).where(df[cols].notna(), None)
        cur = con.executemany(sql, ((*r, now) for r in data.itertuples(index=False, name=None)))
        con.commit()
        print(f"{year}: read {read}, kept {len(df)} for {df['symbol'].nunique()} companies, new {cur.rowcount}",
              flush=True)
    con.close()


# ---------------------------------------------------------------- indices
INDEX_NAMES = {  # names used before November 2015 and until 2018 -> today's
    "CNX NIFTY": "NIFTY 50", "S&P CNX NIFTY": "NIFTY 50", "CNX NIFTY JUNIOR": "NIFTY NEXT 50",
    "CNX 100": "NIFTY 100", "CNX 200": "NIFTY 200", "CNX 500": "NIFTY 500", "S&P CNX 500": "NIFTY 500",
    "CNX MIDCAP": "NIFTY MIDCAP 100", "NIFTY FREE FLOAT MIDCAP 100": "NIFTY MIDCAP 100",
    "CNX SMALLCAP": "NIFTY SMALLCAP 100", "NIFTY FREE FLOAT SMALLCAP 100": "NIFTY SMALLCAP 100",
    "CNX AUTO": "NIFTY AUTO", "CNX BANK": "NIFTY BANK", "BANK NIFTY": "NIFTY BANK", "CNX ENERGY": "NIFTY ENERGY",
    "CNX FINANCE": "NIFTY FINANCIAL SERVICES", "CNX FMCG": "NIFTY FMCG", "CNX IT": "NIFTY IT",
    "CNX MEDIA": "NIFTY MEDIA", "CNX METAL": "NIFTY METAL", "CNX MNC": "NIFTY MNC", "CNX PHARMA": "NIFTY PHARMA",
    "CNX PSU BANK": "NIFTY PSU BANK", "CNX REALTY": "NIFTY REALTY", "CNX CONSUMPTION": "NIFTY INDIA CONSUMPTION",
    "CNX COMMODITIES": "NIFTY COMMODITIES", "CNX DIVIDEND OPPORTUNITIES": "NIFTY DIVIDEND OPPORTUNITIES 50",
    "CNX INFRASTRUCTURE": "NIFTY INFRASTRUCTURE", "CNX PSE": "NIFTY PSE", "CNX SERVICE SECTOR": "NIFTY SERVICES SECTOR",
    "CPSE": "NIFTY CPSE", "NV 20": "NIFTY50 VALUE 20", "NSE QUALITY 30": "NIFTY100 QUALITY 30",
    "NIFTY QUALITY 30": "NIFTY100 QUALITY 30", "CNX 100 EQUAL WEIGHT": "NIFTY100 EQUAL WEIGHT",
    "LIX 15": "NIFTY100 LIQUID 15", "LIX15 MIDCAP": "NIFTY MIDCAP LIQUID 15", "CNX NIFTY SHARIAH": "NIFTY50 SHARIAH",
    "CNX 500 SHARIAH": "NIFTY500 SHARIAH", "CNX SHARIAH25": "NIFTY SHARIAH 25", "CNX ALPHA INDEX": "NIFTY ALPHA 50",
    "CNX HIGH BETA": "NIFTY HIGH BETA 50", "CNX LOW VOLATILITY": "NIFTY LOW VOLATILITY 50",
}
SITE_INDICES = ["NIFTY 50", "NIFTY BANK", "NIFTY 500", "NIFTY NEXT 50", "NIFTY 100", "NIFTY IT", "NIFTY MIDCAP 100",
                "NIFTY PHARMA", "NIFTY FMCG", "NIFTY500 VALUE 50", "NIFTY200 MOMENTUM 30", "NIFTY100 QUALITY 30",
                "NIFTY100 LOW VOLATILITY 30"]
# Days on which NSE's daily file carries another index's figures; the index site has the right ones.
WRONG_IN_FILES = {"NIFTY ALPHA 50": (date(2013, 2, 8), date(2013, 2, 8)),
                  "NIFTY HIGH BETA 50": (date(2014, 7, 14), date(2014, 8, 1))}
MAX_INDEX_MOVE = 0.16  # larger than any real daily move (13% in March 2020, 17.7% up in May 2009)


def load_indices(start: date, end: date) -> None:
    from src.scrapers import index_history
    from src.storage.database import upsert_records
    from src.storage.models import IndexEOD

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as con:
        today = {r[0] for r in con.execute("SELECT DISTINCT index_name FROM index_eod")}
    rows: dict[tuple, dict] = {}
    skipped: dict[str, int] = {}
    for f in sorted((RAW / "indices").glob("*.gz")):
        day = datetime.strptime(f.stem, "%Y%m%d").date()
        for r in csv.DictReader(io.StringIO(gzip.decompress(f.read_bytes()).decode("latin1"))):
            r = {(k or "").strip(): v for k, v in r.items()}
            name = " ".join((r.get("Index Name") or "").upper().split())
            name = INDEX_NAMES.get(name, name)
            close = num(r.get("Closing Index Value"))
            if not close:
                continue
            if name not in today:  # discontinued index
                skipped[name] = skipped.get(name, 0) + 1
                continue
            rows[(name, day)] = {"date": day, "index_name": name, "open": num(r.get("Open Index Value")),
                                 "high": num(r.get("High Index Value")), "low": num(r.get("Low Index Value")),
                                 "close": close, "pe": num(r.get("P/E")), "pb": num(r.get("P/B")),
                                 "div_yield": num(r.get("Div Yield"))}
    print(f"index files: {len(rows)} rows; discontinued indices left out: {sorted(skipped)}", flush=True)
    for name in SITE_INDICES:
        got = index_history.fetch(name, start, end)
        both = [(r["close"], rows[(name, r["date"])]["close"]) for r in got if (name, r["date"]) in rows]
        differ = sum(abs(a / b - 1) > 0.001 for a, b in both)
        for r in got:
            rows.setdefault((name, r["date"]), r)
        print(f"{name}: {len(got)} days from the index site, {len(both)} shared with the files, {differ} differ",
              flush=True)
    for name, (first, final) in WRONG_IN_FILES.items():
        for r in index_history.fetch(name, first, final):
            rows[(name, r["date"])] = r
    last: dict[str, dict] = {}
    for (name, day), r in sorted(rows.items()):
        prev = last.get(name)
        if prev and abs(r["close"] / prev["close"] - 1) > MAX_INDEX_MOVE:
            print(f"CHECK {name}: {prev['date']} {prev['close']} -> {day} {r['close']}")
        last[name] = r
    print("stored:", upsert_records(IndexEOD, list(rows.values())))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["parse", "link", "load", "indices"])
    ap.add_argument("--from-year", type=int, default=2005)
    ap.add_argument("--to-year", type=int, default=2021)
    a = ap.parse_args()
    if a.step == "parse":
        parse(list(range(a.to_year, a.from_year - 1, -1)))
    elif a.step == "indices":
        load_indices(date(a.from_year, 1, 1), date(a.to_year, 9, 30))
    else:
        listed, by_isin = _listed_today()
        runs = _runs(sorted(PARSED.glob("*.parquet")))
        changes, left = link(runs, listed, by_isin)
        kept = set(_config("merged"))
        for old, new, until, source in changes:
            if source != "nse":
                print(f"{source:6} {old} -> {new} from {until}")
        gone = left[~left.index.isin(kept)].sort_values("turnover", ascending=False)
        print(f"{len(runs)} symbols seen, {len(changes)} symbol changes, {len(gone)} left out as no longer listed;"
              f" merged companies found: {sorted(kept & set(left.index))}, not found: {sorted(kept - set(runs.index))}")
        print("largest left out:", ", ".join(f"{s} ({r['last'][:4]})" for s, r in gone.head(60).iterrows()))
        if a.step == "load":
            for source in ("manual", "nse", "isin", "price"):
                sh.save([c[:3] for c in changes if c[3] == source], source)
            print("existing rows moved to today's symbols:", sh.apply_to_prices(sh.load_changes()))
            load(list(range(a.from_year, a.to_year + 1)), listed)
