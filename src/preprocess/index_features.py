"""Index features. Same indicator suite as equities, minus EMAs and beta."""
from __future__ import annotations

from typing import Optional

import numpy as np
from loguru import logger

from . import _panel

_SIGNATURE = ["ret_1d", "sma_20", "atr_14", "high_52w", "low_52w"]


def compute(index_names: Optional[list[str]] = None) -> int:
    panel = _panel.load("index_eod", "index_name", ["close", "high", "low"], index_names)
    if not len(panel):
        logger.info("No index_eod rows — skipping index features.")
        return 0
    # Indices may be missing OHLC; fall back to close-based bands.
    close = panel.values["close"]
    for c in ("high", "low"):
        panel.values[c] = np.where(np.isnan(panel.values[c]), close, panel.values[c])
    written = _panel.update_features("index_features_eod", "index_name", panel, _SIGNATURE,
                                     names=index_names, exclude=("ema_12", "ema_26"))
    logger.info("index_features_eod: {} of {} rows new or changed", written, len(panel))
    return written
