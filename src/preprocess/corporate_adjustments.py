"""Build adjusted OHLC by walking corp_actions backward and applying split/bonus/dividend factors."""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger
from sqlalchemy import func, select

from ..scrapers.action_parse import parse_terms
from ..storage.database import session_scope
from ..storage.models import BhavcopyEOD, CorporateAction
from . import _panel


def _factor_for_action(action_type: str, description: str, prev_close: float | None) -> float:
    """Return the multiplicative factor that converts UNADJUSTED prices BEFORE ex-date
    to ADJUSTED prices comparable with prices on/after ex-date.

    factor < 1 means historical prices are scaled down to align with the post-event level.
    """
    t = parse_terms(description, action_type)
    factor = t.price_factor / t.shares
    if t.dividend and prev_close and prev_close > t.dividend:
        factor *= 1.0 - t.dividend / prev_close
    return factor


_PRICES = ("open", "high", "low", "close")


def load_actions() -> pd.DataFrame:
    """Actions in effect on the last stored day. Announced ones wait for their ex-date."""
    with session_scope() as s:
        last = s.execute(select(func.max(BhavcopyEOD.date))).scalar()
        rows = s.execute(select(CorporateAction.symbol, CorporateAction.action_type,
                                CorporateAction.description, CorporateAction.ex_date)
                         .where(CorporateAction.ex_date <= last)).all() if last else []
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


def adjust(symbols: list[str] | None = None, since: Optional[str] = None,
           actions: Optional[pd.DataFrame] = None) -> tuple[int, _panel.Panel | None]:
    """Refresh equity_adjusted_eod. Returns (rows written, adjusted OHLC panel).

    With `since`, only rows from that date on are read; see _scope for when that is enough.
    """
    bhav = _panel.load("bhavcopy_eod", "symbol", [*_PRICES, "volume"], symbols, since)
    if not len(bhav):
        logger.info("No bhavcopy rows — skipping corporate adjustments.")
        return 0, None
    factor = _adjustment_factors(bhav, load_actions() if actions is None else actions)
    new = {f"adj_{c}": bhav.values[c] * factor for c in _PRICES}
    new["adj_volume"] = np.trunc(bhav.values["volume"] / factor)
    new["adj_factor"] = factor

    stored = _panel.load("equity_adjusted_eod", "symbol", list(new), symbols, since)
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
