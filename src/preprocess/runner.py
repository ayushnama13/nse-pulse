"""Preprocessing orchestrator. Called by the main orchestrator after raw data lands."""
from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from loguru import logger

from . import (
    _scope,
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


def _prices(full: bool) -> dict[str, int]:
    actions = corporate_adjustments.load_actions()
    scopes, fingerprints = _scope.plan(actions, full)
    adjusted = featured = 0
    for scope in scopes:
        n, panel = corporate_adjustments.adjust(scope.symbols, scope.since, actions)
        adjusted += n
        if panel is not None:
            featured += equity_features.compute(scope.symbols, panel, scope.since, scope.write_from)
        del panel
        # Recorded group by group, so an interrupted run carries on where it stopped.
        _scope.done({s: fingerprints[s] for s in scope.symbols})
    return {"corporate_adjustments": adjusted, "equity_features": featured}


def run_all(snapshot_date: Optional[date] = None,
            scrapers: Optional[Iterable[str]] = None, full: bool = False) -> dict[str, int]:
    """Run the preprocessors in dependency order. Returns rows written per module.

    `scrapers` limits the run to stages fed by those scrapers; None runs everything.
    `full` re-checks the whole price history instead of only what can have changed.
    """
    changed = None if scrapers is None else set(scrapers)

    def needed(inputs: set[str]) -> bool:
        return changed is None or bool(changed & inputs)

    logger.info("Preprocessing run starting (snapshot={})", snapshot_date)
    counts: dict[str, int] = {}

    if needed(_PRICE_INPUTS):
        counts.update(_prices(full))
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

    if needed(_PRICE_INPUTS):
        try:
            from ..screener import long_term
            counts["long_term_ideas"] = long_term.refresh()
        except Exception as e:
            logger.warning("long_term.refresh failed: {}", e)
            counts["long_term_ideas"] = 0
        try:
            from ..screener import pages
            counts["price_lines"] = pages.refresh_lines()
        except Exception as e:
            logger.warning("pages.refresh_lines failed: {}", e)
            counts["price_lines"] = 0

    logger.info("Preprocessing complete: {}", counts)
    return counts
