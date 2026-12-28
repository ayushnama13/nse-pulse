"""Preprocessing writes only new or changed rows, and only runs the stages it needs."""
from datetime import date, timedelta

import numpy as np
import pytest
from sqlalchemy import delete, func, select

from src.preprocess import _scope, corporate_adjustments, equity_features, index_features, options_analytics, runner
from src.storage.database import init_db, session_scope, upsert_records
from src.storage.models import (
    BhavcopyEOD, CorporateAction, EquityAdjustedEOD, EquityFeaturesEOD, IndexEOD, OptionChain,
)

START = date(2025, 1, 1)
DAYS = 60


def _bars(key: str, name: str, days, **extra) -> list[dict]:
    rng = np.random.default_rng(len(name))
    px = 100 + rng.standard_normal(DAYS).cumsum() * 0.5
    return [{"date": START + timedelta(days=i), key: name, "open": px[i], "high": px[i] * 1.01,
             "low": px[i] * 0.99, "close": px[i], **extra} for i in days]


@pytest.fixture
def seeded():
    init_db()
    eq = {"series": "EQ", "volume": 1001}
    upsert_records(BhavcopyEOD, _bars("symbol", "AAA", range(DAYS), **eq)
                   + _bars("symbol", "GAPPY", range(0, DAYS, 2), **eq)
                   + _bars("symbol", "ONE", [5], **eq))
    upsert_records(IndexEOD, _bars("index_name", "NIFTY 50", range(DAYS)))


def _refresh() -> tuple[int, int, int]:
    n, panel = corporate_adjustments.adjust()
    return n, equity_features.compute(panel=panel), index_features.compute()


def _row(model, symbol, day):
    with session_scope() as s:
        return s.execute(select(model).where(model.symbol == symbol, model.date == day)).scalar_one()


def test_second_run_writes_nothing(seeded):
    assert _refresh() == (DAYS + DAYS // 2 + 1, DAYS + DAYS // 2, DAYS)  # ONE has no features
    assert _refresh() == (0, 0, 0)
    assert equity_features.compute() == 0  # same answer when read back from the table


def test_missing_rows_are_restored(seeded):
    _refresh()
    last = START + timedelta(days=DAYS - 1)
    before = _row(EquityFeaturesEOD, "AAA", last).ema_26
    with session_scope() as s:
        s.execute(delete(EquityFeaturesEOD).where(EquityFeaturesEOD.date == last))
    assert _refresh() == (0, 1, 0)
    assert _row(EquityFeaturesEOD, "AAA", last).ema_26 == before


def test_new_split_rewrites_only_that_symbol(seeded):
    _refresh()
    ex = START + timedelta(days=30)
    upsert_records(CorporateAction, [{"id": 1, "symbol": "AAA", "action_type": "SPLIT",
                                      "description": "10:1", "ex_date": ex}])
    adjusted, features, indices = _refresh()
    assert (adjusted, indices) == (30, 0)
    assert 0 < features <= DAYS
    raw = _bars("symbol", "AAA", [29])[0]["close"]
    day_before = _row(EquityAdjustedEOD, "AAA", ex - timedelta(days=1))
    assert day_before.adj_close == pytest.approx(raw / 10)
    assert day_before.adj_volume == 10010
    assert _row(EquityAdjustedEOD, "AAA", ex).adj_factor == 1.0
    assert _refresh() == (0, 0, 0)


def test_announced_split_waits_for_its_date(seeded):
    ex = START + timedelta(days=DAYS)
    upsert_records(CorporateAction, [{"symbol": "AAA", "action_type": "SPLIT", "ex_date": ex,
                                      "description": "Split From Rs 10/- To Rs 2/-"}])
    runner.run_all(scrapers=["bhavcopy", "corp_actions"])
    assert _row(EquityAdjustedEOD, "AAA", ex - timedelta(days=1)).adj_factor == 1.0
    bar = _bars("symbol", "AAA", [DAYS - 1], series="EQ", volume=1001)[0]
    upsert_records(BhavcopyEOD, [{**bar, "date": ex}])
    runner.run_all(scrapers=["bhavcopy"])
    assert _row(EquityAdjustedEOD, "AAA", START).adj_factor == pytest.approx(0.2)
    assert _row(EquityAdjustedEOD, "AAA", ex).adj_factor == 1.0


def test_interrupted_run_is_repaired(seeded):
    """Adjusted prices saved but features not: the next run still fixes the features."""
    _refresh()
    upsert_records(CorporateAction, [{"id": 1, "symbol": "AAA", "action_type": "BONUS",
                                      "description": "1:1", "ex_date": START + timedelta(days=40)}])
    assert corporate_adjustments.compute() == 40
    n, features, _ = _refresh()
    assert n == 0 and features > 0


def test_only_stages_with_new_inputs_run(seeded):
    assert runner.run_all(scrapers=["news", "bulk_deals"]) == {}
    assert set(runner.run_all(scrapers=["fii_dii"])) == {"flow_features"}
    assert {"corporate_adjustments", "equity_features", "anomaly"} <= set(runner.run_all(scrapers=["bhavcopy"]))


def test_analysed_option_snapshots_are_skipped():
    init_db()
    from datetime import time
    upsert_records(OptionChain, [{
        "snapshot_date": START, "snapshot_time": time(15, 30), "symbol": "NIFTY",
        "expiry_date": START + timedelta(days=7), "strike_price": 100.0, "option_type": t,
        "ltp": 2.0, "iv": 15.0, "oi": 10, "volume": 5, "spot_price": 100.0} for t in ("CE", "PE")])
    assert options_analytics.compute() == 3
    assert options_analytics.compute() == 0


def test_upsert_updates_and_keeps_created_at(seeded):
    before = _row(BhavcopyEOD, "ONE", START + timedelta(days=5)).created_at
    upsert_records(BhavcopyEOD, _bars("symbol", "ONE", [5], series="BE", volume=7))
    after = _row(BhavcopyEOD, "ONE", START + timedelta(days=5))
    assert (after.series, after.volume, after.created_at) == ("BE", 7, before)
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(BhavcopyEOD).where(BhavcopyEOD.symbol == "ONE")) == 1


def _all_features():
    cols = [c.name for c in EquityFeaturesEOD.__table__.columns if c.name != "created_at"]
    with session_scope() as s:
        rows = s.execute(select(*[EquityFeaturesEOD.__table__.c[c] for c in cols])
                         .order_by(EquityFeaturesEOD.symbol, EquityFeaturesEOD.date)).all()
    return [r[:2] for r in rows], np.array([r[2:] for r in rows], dtype=float)


def test_recent_window_gives_the_same_values_as_full_history(monkeypatch):
    """A daily run that reads only recent rows must store what a full run would."""
    monkeypatch.setattr(_scope, "WINDOW_DAYS", 900)
    init_db()
    n = 1600
    rng = np.random.default_rng(3)
    names = ["PEAKED", "RARE", "PAYER"]  # PEAKED tops out long before the window starts
    rows = {}
    for name in names:
        drift = np.where(np.arange(n) < 300, 0.004, -0.0005) if name == "PEAKED" else 0.0003
        px = 100 * np.exp(np.cumsum(rng.standard_normal(n) * 0.01 + drift))
        rows[name] = [{"date": START + timedelta(days=i), "symbol": name, "series": "EQ", "volume": 1000,
                       "open": px[i], "high": px[i] * 1.01, "low": px[i] * 0.99, "close": px[i]}
                      for i in range(0, n, 9 if name == "RARE" else 1)]
    index = [{"date": START + timedelta(days=i), "index_name": "NIFTY 50", "close": 100 + i * 0.1 + i % 7}
             for i in range(n)]
    cut = START + timedelta(days=n - 5)
    upsert_records(IndexEOD, index)
    upsert_records(BhavcopyEOD, [r for v in rows.values() for r in v if r["date"] < cut])
    runner._prices(full=False)
    upsert_records(BhavcopyEOD, [r for v in rows.values() for r in v if r["date"] >= cut])
    upsert_records(CorporateAction, [{"id": 1, "symbol": "PAYER", "action_type": "DIVIDEND",
                                      "description": "Dividend Rs 5", "ex_date": cut}])

    scopes, _ = _scope.plan(corporate_adjustments.load_actions())
    assert [(s.symbols, bool(s.since)) for s in scopes] == [(["PAYER", "RARE"], False), (["PEAKED"], True)]
    assert runner._prices(full=False)["equity_features"] < n + 200
    keys, windowed = _all_features()
    with session_scope() as s:
        s.execute(delete(EquityFeaturesEOD))
        s.execute(delete(EquityAdjustedEOD))
    runner._prices(full=True)
    keys_full, full = _all_features()
    assert keys == keys_full
    np.testing.assert_allclose(windowed, full, rtol=1e-6, atol=1e-6, equal_nan=True)
    assert runner._prices(full=True) == {"corporate_adjustments": 0, "equity_features": 0}
