"""Build adjusted OHLC by walking corp_actions backward and applying split/bonus/dividend factors."""
from __future__ import annotations

import re
from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger
from sqlalchemy import select

from ..storage.database import session_scope
from ..storage.models import CorporateAction
from . import _panel


_RATIO_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)")
_FV_RE = re.compile(r"from\s+(?:rs\.?|re\.?|inr|₹)?\s*(\d+(?:\.\d+)?).*?to\s+(?:rs\.?|re\.?|inr|₹)?\s*(\d+(?:\.\d+)?)", re.I | re.S)
_DIVIDEND_AMT_RE = re.compile(r"(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)")


def _split_factor(description: str) -> Optional[float]:
    """For a split 'face value Rs.10 → Rs.1', adj_factor = 10/1 = 10 means OLD price /= 10."""
    m = _FV_RE.search(description or "") or _RATIO_RE.search(description or "")
    if not m:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    if a > 0 and b > 0:
        return a / b
    return None


def _bonus_factor(description: str) -> Optional[float]:
    """Bonus 'X:Y' means X new shares for every Y held → multiplier = (X+Y)/Y."""
    m = _RATIO_RE.search(description or "")
    if not m:
        return None
    new, held = float(m.group(1)), float(m.group(2))
    if held > 0:
        return (new + held) / held
    return None


def _dividend_amount(description: str) -> Optional[float]:
    m = _DIVIDEND_AMT_RE.search((description or "").lower())
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _factor_for_action(action_type: str, description: str, prev_close: float | None) -> float:
    """Return the multiplicative factor that converts UNADJUSTED prices BEFORE ex-date
    to ADJUSTED prices comparable with prices on/after ex-date.

    factor < 1 means historical prices are scaled down to align with the post-event level.
    """
    at = (action_type or "").upper()
    if at == "SPLIT":
        f = _split_factor(description)
        if f and f > 0:
            return 1.0 / f  # historical prices divided by f
    elif at == "BONUS":
        f = _bonus_factor(description)
        if f and f > 0:
            return 1.0 / f
    elif at == "DIVIDEND":
        amt = _dividend_amount(description)
        if amt and prev_close and prev_close > 0:
            return max(0.001, 1.0 - (amt / prev_close))
    return 1.0


_PRICES = ("open", "high", "low", "close")


def _load_corp_actions() -> pd.DataFrame:
    with session_scope() as s:
        rows = s.execute(select(CorporateAction.symbol, CorporateAction.action_type,
                                CorporateAction.description, CorporateAction.ex_date)).all()
    df = pd.DataFrame(rows, columns=["symbol", "action_type", "description", "ex_date"])
    return df.dropna(subset=["ex_date"]).sort_values(["symbol", "ex_date"], kind="stable")


def _adjustment_factors(bhav: _panel.Panel, actions: pd.DataFrame) -> np.ndarray:
    """Per row, the product of the factors of every action with a later ex-date."""
    factor = np.ones(len(bhav))
    bounds = bhav.bounds
    code_of = {name: i for i, name in enumerate(bhav.names)}
    for ev in actions.itertuples(index=False):
        code = code_of.get(ev.symbol)
        if code is None:
            continue
        start = bounds[code]
        ex = np.datetime64(ev.ex_date, "D").astype(np.int64)
        end = start + np.searchsorted(bhav.day[start:bounds[code + 1]], ex)
        if end == start:
            continue
        # Raw close on the day before the ex-date, used for dividend amounts.
        prev_close = float(bhav.values["close"][end - 1])
        factor[start:end] *= _factor_for_action(ev.action_type, ev.description or "", prev_close)
    return factor


def adjust(symbols: list[str] | None = None) -> tuple[int, _panel.Panel | None]:
    """Refresh equity_adjusted_eod. Returns (rows written, adjusted OHLC panel)."""
    bhav = _panel.load("bhavcopy_eod", "symbol", [*_PRICES, "volume"], symbols)
    if not len(bhav):
        logger.info("No bhavcopy rows — skipping corporate adjustments.")
        return 0, None
    factor = _adjustment_factors(bhav, _load_corp_actions())
    new = {f"adj_{c}": bhav.values[c] * factor for c in _PRICES}
    new["adj_volume"] = np.trunc(bhav.values["volume"] / factor)
    new["adj_factor"] = factor

    stored = _panel.load("equity_adjusted_eod", "symbol", list(new), symbols)
    rows = _panel.changed_rows(bhav, new, stored)
    del stored
    values = {c: v[rows] for c, v in new.items()}
    values["adj_volume"] = values["adj_volume"].astype(np.int64)
    written = _panel.write("equity_adjusted_eod", "symbol", bhav, rows, values)
    logger.info("equity_adjusted_eod: {} of {} rows new or changed", written, len(bhav))
    return written, _panel.Panel(bhav.names, bhav.code, bhav.day,
                                 {c: new[f"adj_{c}"] for c in ("close", "high", "low")})


def compute(symbols: list[str] | None = None) -> int:
    return adjust(symbols)[0]
