"""Fill price_daily, which the company pages and scores read, from the adjusted prices."""
from __future__ import annotations

from loguru import logger
from sqlalchemy import text

from ..storage.database import get_engine

_KEEP_DAYS = 370  # the company page charts one year

_SQL = text("""
    INSERT INTO price_daily (symbol, date, open, high, low, close, volume, delivery_qty, delivery_pct, vwap)
    SELECT a.symbol, a.date, a.adj_open, a.adj_high, a.adj_low, a.adj_close, a.adj_volume,
           b.delivery_volume, b.delivery_pct,
           CASE WHEN b.volume > 0 THEN b.turnover / b.volume * a.adj_factor END
    FROM equity_adjusted_eod a
    JOIN bhavcopy_eod b ON b.date = a.date AND b.symbol = a.symbol
    JOIN companies c ON c.symbol = a.symbol
    WHERE a.date >= date((SELECT max(date) FROM equity_adjusted_eod), :window)
    ON CONFLICT (symbol, date) DO UPDATE SET
        open=excluded.open, high=excluded.high, low=excluded.low, close=excluded.close,
        volume=excluded.volume, delivery_qty=excluded.delivery_qty,
        delivery_pct=excluded.delivery_pct, vwap=excluded.vwap
    WHERE price_daily.close IS NOT excluded.close
       OR price_daily.delivery_qty IS NOT excluded.delivery_qty
""")


def compute() -> int:
    with get_engine().begin() as con:
        if not con.execute(text("SELECT 1 FROM sqlite_master WHERE name = 'price_daily'")).first():
            return 0  # fundamentals tables not installed
        written = con.execute(_SQL, {"window": f"-{_KEEP_DAYS} days"}).rowcount
    logger.info("price_daily: {} rows new or changed", written)
    return written
