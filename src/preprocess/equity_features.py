"""Equity feature engineering on top of equity_adjusted_eod."""
from __future__ import annotations

from typing import Optional

import pandas as pd
from loguru import logger

from . import _panel

_BENCHMARK = "NIFTY 50"
# ret_1d, ema_12 and atr_14 react to prices, the 52-week pair to highs and lows that
# atr can miss, and beta to the benchmark.
_SIGNATURE = ["ret_1d", "ema_12", "atr_14", "high_52w", "low_52w", "beta_60d"]


def _load_adjusted(symbols: Optional[list[str]] = None) -> _panel.Panel:
    p = _panel.load("equity_adjusted_eod", "symbol", ["adj_close", "adj_high", "adj_low"], symbols)
    p.values = {c.removeprefix("adj_"): v for c, v in p.values.items()}
    return p


def _load_benchmark_close() -> Optional[pd.Series]:
    p = _panel.load("index_eod", "index_name", ["close"], [_BENCHMARK])
    return pd.Series(p.values["close"], index=p.day) if len(p) else None


def compute(symbols: Optional[list[str]] = None, panel: Optional[_panel.Panel] = None,
            since: Optional[str] = None, write_from: Optional[str] = None) -> int:
    """Refresh equity_features_eod. `panel` skips re-reading prices just adjusted."""
    if panel is None:
        panel = _load_adjusted(symbols)
    if not len(panel):
        logger.info("No adjusted rows — skipping equity features.")
        return 0
    bench = _load_benchmark_close()
    signature = _SIGNATURE if bench is not None else _SIGNATURE[:-1]
    written = _panel.update_features("equity_features_eod", "symbol", panel, signature, bench, symbols,
                                     since=since, write_from=write_from)
    logger.info("equity_features_eod: {} of {} rows new or changed", written, len(panel))
    return written
