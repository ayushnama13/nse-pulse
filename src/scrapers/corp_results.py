"""Quarterly results filings.

NSE moved these to "integrated filings" in 2025; `corporates-financial-results` only
returns quarters up to December 2024.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from loguru import logger

from src.scrapers.base import _fmt_dd_mm_yyyy, _load_endpoints
from src.session import NSESession

_PAGE_SIZE = 2000


def parse_results(items: list[dict[str, Any]]) -> list[dict]:
    """One row per company and quarter: the latest filing, consolidated if there is one."""
    best: dict[tuple, tuple] = {}
    for item in items:
        symbol = (item.get("symbol") or "").strip()
        if not symbol or not item.get("qe_Date"):
            continue
        end = datetime.strptime(item["qe_Date"], "%d-%b-%Y").date()
        start = date(end.year, end.month - 2, 1) if end.month > 2 else date(end.year - 1, end.month + 10, 1)
        consolidated = item.get("consolidated") == "Consolidated"
        filed = datetime.strptime(item["creation_Date"], "%d-%b-%Y %H:%M:%S")
        rank = (consolidated, filed)
        key = (symbol, end)
        if key in best and best[key][0] >= rank:
            continue
        best[key] = (rank, {
            "symbol": symbol,
            "from_date": start.isoformat(),
            "to_date": end.isoformat(),
            "period": "Quarterly",
            "audited": item.get("audited"),
            "cumulative": "Non-cumulative",
            "consolidated": "Consolidated" if consolidated else "Non-Consolidated",
            "xbrl_link": item.get("xbrl"),
        })
    return [row for _, row in best.values()]


def fetch_financial_results(session: NSESession, from_date: date | None = None,
                            to_date: date | None = None) -> list[dict]:
    """Results filed in the window; defaults to the last 30 days."""
    to_date = to_date or date.today()
    from_date = from_date or to_date - timedelta(days=29)
    url = _load_endpoints()["corporate"]["results"]
    items: list[dict] = []
    page = 1
    while True:
        data = session.get(url, params={
            "index": "equities", "type": "Integrated Filing- Financials",
            "from_date": _fmt_dd_mm_yyyy(from_date), "to_date": _fmt_dd_mm_yyyy(to_date),
            "page": page, "size": _PAGE_SIZE,
        })
        batch = data.get("data", [])
        items += batch
        if len(batch) < _PAGE_SIZE or len(items) >= data.get("totalCount", 0):
            break
        page += 1
    records = parse_results(items)
    logger.info("Fetched {} results filings covering {} company-quarters", len(items), len(records))
    return records
