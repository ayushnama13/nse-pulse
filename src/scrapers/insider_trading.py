"""Insider trades from NSE's XBRL filings.

In May 2026 NSE stopped adding to `corporates-pit`. The replacement lists filings
only; the trades are in one small XML file per filing.
"""
from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Iterator

from curl_cffi import requests
from loguru import logger

from src.scrapers.base import _fmt_dd_mm_yyyy, _load_endpoints
from src.scrapers.disclosure_loaders import _date, _number, _text
from src.session import NSESession

_WORKERS = 4
_PAUSE_SECONDS = 0.7  # per worker, after each file
_PREFIX = "SecuritiesAcquiredOrDisposed"
_DATE = "DateOfAllotmentAdviceOrAcquisitionOfSharesOrSaleOfSharesSpecify"
# Keep the wording of the rows loaded from the old feed.
_WORDING = {"Promoter": "Promoters", "Equity": "Equity Shares"}


def list_filings(session: NSESession, from_date: date, to_date: date) -> list[dict]:
    """Filings broadcast in the window, oldest first so that revisions win."""
    data = session.get(_load_endpoints()["corporate"]["insider"], params={
        "index": "equities",
        "from_date": _fmt_dd_mm_yyyy(from_date),
        "to_date": _fmt_dd_mm_yyyy(to_date),
    })
    filings = [f for f in data.get("data", []) if f.get("xmlFileName") and f.get("symbol")]
    return sorted(filings, key=lambda f: datetime.strptime(f["broadcastDateTime"], "%d-%b-%Y %H:%M:%S"))


def parse_filing(content: bytes, filing: dict[str, Any]) -> list[dict]:
    """One record per trade disclosed in the filing."""
    trades: dict[str, dict[str, str]] = {}
    for element in ET.fromstring(content):
        context = element.get("contextRef")
        if context and context != "MainI" and element.text:
            trades.setdefault(context, {})[element.tag.rsplit("}", 1)[-1]] = element.text

    def word(value: str | None) -> str | None:
        text = _text(value)
        return _WORDING.get(text, text)

    records = []
    for t in trades.values():
        person, kind = _text(t.get("NameOfThePerson")), _text(t.get(f"{_PREFIX}TransactionType"))
        from_date = _date(t.get(f"{_DATE}FromDate"))
        if not person or not kind or not from_date:
            continue
        shares, held = _number(t.get(f"{_PREFIX}NumberOfSecurity")), _number(
            t.get("SecuritiesHeldPostAcquistionOrDisposalNumberOfSecurity"))  # NSE's spelling
        records.append({
            "symbol": filing["symbol"].strip(),
            "person_name": person,
            "transaction_type": kind,
            "from_date": from_date,
            "category": word(t.get("CategoryOfPerson")),
            "securities_type": word(t.get("TypeOfInstrument")),
            "no_of_shares": int(shares) if shares is not None else None,
            "value": _number(t.get(f"{_PREFIX}ValueOfSecurity")),
            "to_date": _date(t.get(f"{_DATE}ToDate")),
            "broadcast_date": _date(filing["broadcastDateTime"]),
            "post_holding": int(held) if held is not None else None,
        })
    return records


def _download(filing: dict) -> bytes | None:
    """The filing's XML, or None if NSE no longer has the file."""
    for attempt in range(3):
        try:
            r = requests.get(filing["xmlFileName"], impersonate="chrome", timeout=20)
        except requests.RequestsError:
            time.sleep(5 * (attempt + 1))
            continue
        time.sleep(_PAUSE_SECONDS)
        if r.status_code == 200:
            return r.content
        if r.status_code == 404:
            return None
        if r.status_code in (403, 429):
            break  # being throttled: stop instead of pushing on
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"could not download {filing['xmlFileName']}")


def iter_trades(filings: Iterable[dict]) -> Iterator[tuple[dict, list[dict]]]:
    """Yield (filing, records) in the given order. Raises if NSE starts refusing."""
    filings = list(filings)
    with ThreadPoolExecutor(_WORKERS) as pool:
        for i in range(0, len(filings), 100):
            part = filings[i:i + 100]
            for filing, content in zip(part, pool.map(_download, part)):
                try:
                    yield filing, parse_filing(content, filing) if content else []
                except ET.ParseError as exc:
                    logger.warning("Unreadable insider filing {}: {}", filing["xmlFileName"], exc)
                    yield filing, []


def fetch_insider_trading(session: NSESession, from_date: date | None = None,
                          to_date: date | None = None) -> list[dict]:
    """Trades disclosed in the window; defaults to the last 7 days."""
    to_date = to_date or date.today()
    filings = list_filings(session, from_date or to_date - timedelta(days=6), to_date)
    records = [{k: v for k, v in r.items() if k != "post_holding"}
               for _, rows in iter_trades(filings) for r in rows]
    logger.info("Fetched {} insider trades from {} filings", len(records), len(filings))
    return records
