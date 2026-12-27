"""Preprocessing orchestrator. Called by the main orchestrator after raw data lands."""
from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from loguru import logger

from . import (
    anomaly,
    company_prices,
    corporate_adjustments,
    equity_features,
    flow_features,
    fundamentals,
    index_features,
    options_analytics,
)


# Scrapers whose data each stage is computed from. Anything else (news, bulk deals,
# insider filings, ...) leaves the derived tables untouched.
_PRICE_INPUTS = {"bhavcopy", "corp_actions", "index_eod"}
_ANOMALY_INPUTS = _PRICE_INPUTS | {"delivery"}


def run_all(snapshot_date: Optional[date] = None,
            scrapers: Optional[Iterable[str]] = None) -> dict[str, int]:
    """Run the preprocessors in dependency order. Returns rows written per module.

    `scrapers` limits the run to stages fed by those scrapers; None runs everything.
    """
    changed = None if scrapers is None else set(scrapers)

    def needed(inputs: set[str]) -> bool:
        return changed is None or bool(changed & inputs)

    logger.info("Preprocessing run starting (snapshot={})", snapshot_date)
    counts: dict[str, int] = {}

    if needed(_PRICE_INPUTS):
        counts["corporate_adjustments"], panel = corporate_adjustments.adjust()
        counts["equity_features"] = equity_features.compute(panel=panel)
        del panel
    if needed(_ANOMALY_INPUTS):
        counts["price_daily"] = company_prices.compute()
    if needed({"index_eod"}):
        counts["index_features"] = index_features.compute()

    if needed({"option_chain"}):
        snap_dates = [snapshot_date] if snapshot_date else None
        counts["options_analytics"] = options_analytics.compute(snap_dates)

    if needed({"fii_dii"}):
        counts["flow_features"] = flow_features.compute()

    # Cross-sectional + anomaly features depend on equity_features above.
    if needed(_ANOMALY_INPUTS):
        try:
            counts["anomaly"] = anomaly.compute()
        except Exception as e:
            logger.warning("anomaly.compute failed: {}", e)
            counts["anomaly"] = 0

    # Fundamentals: refresh PE/PB on any imported rows.
    if needed({"bhavcopy"}):
        try:
            counts["fundamentals_pe_pb"] = fundamentals.compute_pe_pb()
        except Exception as e:
            logger.warning("fundamentals.compute_pe_pb failed: {}", e)
            counts["fundamentals_pe_pb"] = 0

    logger.info("Preprocessing complete: {}", counts)
    return counts
