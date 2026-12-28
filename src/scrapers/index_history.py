"""NIFTY index levels from niftyindices.com, for years before NSE's daily index files."""
from __future__ import annotations

import json
from datetime import date, datetime

from curl_cffi import requests

_PAGE = "https://www.niftyindices.com/reports/historical-data"
_API = "https://www.niftyindices.com/BackPage/"
_HEADERS = {"Content-Type": "application/json; charset=UTF-8", "Referer": _PAGE,
            "X-Requested-With": "XMLHttpRequest"}


def _f(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _call(s, method: str, name: str, start: date, end: date) -> list[dict]:
    info = f"{{'name':'{name}','startDate':'{start:%d-%b-%Y}','endDate':'{end:%d-%b-%Y}','indexName':'{name}'}}"
    r = s.post(_API + method, data=json.dumps({"cinfo": info}), headers=_HEADERS, timeout=40)
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, list) else []


def fetch(name: str, start: date, end: date) -> list[dict]:
    """Daily OHLC with PE, PB and dividend yield, one request pair per calendar year."""
    s = requests.Session(impersonate="chrome")
    s.get(_PAGE, timeout=30)
    rows: dict[date, dict] = {}
    for year in range(start.year, end.year + 1):
        a, b = max(start, date(year, 1, 1)), min(end, date(year, 12, 31))
        for r in _call(s, "getHistoricaldatatabletoString", name, a, b):
            d = datetime.strptime(r["HistoricalDate"], "%d %b %Y").date()
            if _f(r["CLOSE"]):
                rows[d] = {"date": d, "index_name": name.upper(), "open": _f(r["OPEN"]), "high": _f(r["HIGH"]),
                           "low": _f(r["LOW"]), "close": _f(r["CLOSE"]), "pe": None, "pb": None, "div_yield": None}
        for r in _call(s, "getpepbHistoricaldataDBtoString", name, a, b):
            d = datetime.strptime(r["DATE"], "%d %b %Y").date()
            if d in rows:
                rows[d].update(pe=_f(r["pe"]), pb=_f(r["pb"]), div_yield=_f(r["divYield"]))
    return [rows[d] for d in sorted(rows)]
