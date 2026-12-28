#!/usr/bin/env python3
"""Download NSE's daily share price, delivery and index files for a past period.

Files are kept gzip/zip-compressed in data/history_raw/{shares,delivery,indices}; nothing is
written to the database (see build_price_history.py). Safe to stop and rerun: days already
saved, or known to have no file, are skipped. Usage: fetch_price_history.py --from 2005-01-01 --to 2021-10-01
"""
from __future__ import annotations

import argparse
import gzip
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import requests

RAW = Path(__file__).resolve().parents[1] / "data" / "history_raw"
BASE = "https://nsearchives.nseindia.com"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"}
INDEX_FILES_FROM = date(2010, 6, 1)  # no earlier index files exist
MAX_FAILURES = 8

_local = threading.local()
_stop = threading.Event()
_failures = 0
_lock = threading.Lock()


def shares_url(d: date) -> str:
    mon = d.strftime("%b").upper()
    return f"{BASE}/content/historical/EQUITIES/{d.year}/{mon}/cm{d:%d}{mon}{d.year}bhav.csv.zip"


def delivery_url(d: date) -> str:
    return f"{BASE}/archives/equities/mto/MTO_{d:%d%m%Y}.DAT"


def index_url(d: date) -> str:
    return f"{BASE}/content/indices/ind_close_all_{d:%d%m%Y}.csv"


KINDS = {"shares": (shares_url, "zip"), "delivery": (delivery_url, "gz"), "indices": (index_url, "gz")}


def raw_path(kind: str, d: date) -> Path:
    return RAW / kind / f"{d:%Y%m%d}.{KINDS[kind][1]}"


def _download(url: str) -> bytes | None:
    """File content, or None if NSE has no such file. Raises after repeated failures."""
    global _failures
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
        _local.s.headers.update(UA)
    error = None
    for wait in (2, 10, 30, 0):
        if _stop.is_set():
            raise RuntimeError("stopped")
        try:
            r = _local.s.get(url, timeout=30)
            if r.status_code == 404:
                return None
            if r.status_code == 200 and not r.content[:200].lstrip().lower().startswith((b"<!doc", b"<html")):
                with _lock:
                    _failures = 0
                return r.content
            error = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            error = type(e).__name__
        time.sleep(wait)
    with _lock:
        _failures += 1
        if _failures >= MAX_FAILURES:
            _stop.set()
    raise RuntimeError(f"{error} for {url}")


def fetch(kind: str, d: date, delay: float) -> str:
    path = raw_path(kind, d)
    missing = path.with_suffix(".missing")
    if path.exists():
        return "saved"
    if missing.exists():
        return "missing"
    try:
        content = _download(KINDS[kind][0](d))
    except RuntimeError as e:
        if not _stop.is_set():
            print("failed", e, flush=True)
        return "failed"
    finally:
        time.sleep(delay)
    if content is None:
        missing.touch()
        return "missing"
    tmp = path.with_suffix(".part")
    tmp.write_bytes(content if path.suffix == ".zip" else gzip.compress(content, 6))
    tmp.replace(path)
    return "saved"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    ap.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    ap.add_argument("--delay", type=float, default=0.3, help="pause after each file, per connection")
    a = ap.parse_args()
    if a.start > a.end:
        ap.error("--from must be on or before --to")
    for kind in KINDS:
        (RAW / kind).mkdir(parents=True, exist_ok=True)

    count = {k: {"saved": 0, "missing": 0, "failed": 0} for k in KINDS}
    days = [a.end - timedelta(days=i) for i in range((a.end - a.start).days + 1)]
    began = time.time()

    def one_day(d: date) -> None:
        # Weekends are tried too: NSE has held sessions on some of them.
        if _stop.is_set():
            return
        got = fetch("shares", d, a.delay)
        with _lock:
            count["shares"][got] += 1
        if got != "saved":
            return
        for kind in ("delivery", "indices"):
            if kind == "indices" and d < INDEX_FILES_FROM:
                continue
            res = fetch(kind, d, a.delay)
            with _lock:
                count[kind][res] += 1

    with ThreadPoolExecutor(4) as pool:
        for n, _ in enumerate(pool.map(one_day, days), 1):
            if n % 100 == 0:
                print(f"{n}/{len(days)} days, {time.time() - began:.0f}s, {count}", flush=True)
    print("STOPPED: NSE kept refusing, rerun later" if _stop.is_set() else "DONE", count, flush=True)
    raise SystemExit(1 if _stop.is_set() or any(c["failed"] for c in count.values()) else 0)


if __name__ == "__main__":
    main()
