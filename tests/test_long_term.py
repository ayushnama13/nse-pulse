"""Long-term ideas: the safety checks, the ranking and the warnings."""
import json

import numpy as np
import pandas as pd
import pytest

from src.preprocess._panel import _raw_connection
from src.screener import long_term as lt
from src.storage.database import init_db

DAYS = pd.bdate_range("2025-10-01", "2026-12-24").strftime("%Y-%m-%d")
QUARTERS = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]


def inputs(**change) -> lt.Inputs:
    """Four sound companies; A is the cheapest and fastest growing, D the dearest."""
    names = list("ABCD")
    n = len(names)
    prices = pd.DataFrame({s: np.linspace(100, 160 - 10 * i, len(DAYS)) for i, s in enumerate(names)}, index=DAYS)
    annual = pd.DataFrame([
        dict(fiscal_year=y, symbol=s, pat_cr=100 + 10 * (y - 2022), cfo_cr=120, roe=18, debt_to_equity=0.2)
        for y in range(2022, 2027) for s in names]).set_index(["fiscal_year", "symbol"]).astype(float)
    grow = np.array([60, 50, 45, 42])[:, None]
    profit = pd.DataFrame(np.hstack([np.full((n, 4), 30.0), np.repeat(grow, 4, 1).astype(float)]), names, QUARTERS)
    d = dict(prices=prices, turnover=pd.Series(1e8, names), close=prices.iloc[-1],
             market_cap=pd.Series([2000.0, 3000, 4000, 9000], names),
             industry=pd.Series(["Chemicals", "Chemicals", "Power", lt.FINANCIALS], names),
             pledge=pd.Series(dtype=float), annual=annual, profit_q=profit, revenue_q=profit * 10, fiscal_year=2026)
    d.update(change)
    return lt.Inputs(**d)


def test_ranks_the_cheap_growing_rising_company_first():
    ranked, counts = lt.rank(inputs())
    assert list(ranked.index)[0] == "A" and list(ranked.index)[-1] == "D"
    assert counts == {"checked": 4, "passed": 4, "shown": 4}
    assert ranked.pe["A"] == pytest.approx(2000 / 240)
    assert ranked.yearly_profit["A"] == [100, 110, 120, 130, 140, 240]


@pytest.mark.parametrize("col,value,dropped", [
    ("pat_cr", -5, {"A", "D"}), ("roe", -40, {"A", "D"}), ("debt_to_equity", 1.5, {"A"}), ("cfo_cr", -500, {"A"})])
def test_failing_a_check_removes_a_company_but_lenders_skip_cash_and_debt(col, value, dropped):
    annual = inputs().annual
    for s in ("A", "D"):
        annual.loc[(2026, s), col] = value
    ranked, _ = lt.rank(inputs(annual=annual))
    assert set("ABCD") - set(ranked.index) == dropped


def test_pledged_thinly_traded_and_missing_results_are_left_out():
    thin = pd.Series([1e8, 1e8, 1e6, 1e8], list("ABCD"))
    profit = inputs().profit_q
    profit.loc["D", "2026-09-30"] = np.nan
    ranked, counts = lt.rank(inputs(pledge=pd.Series({"B": 25.0}), turnover=thin, profit_q=profit))
    assert list(ranked.index) == ["A"] and counts["checked"] == 3


def test_a_gap_in_the_quarters_is_refused():
    d = inputs()
    with pytest.raises(ValueError):
        lt.rank(inputs(profit_q=d.profit_q.drop(columns="2025-12-31"), revenue_q=d.revenue_q.drop(columns="2025-12-31")))


def test_warnings():
    r = pd.Series(dict(industry="Chemicals", pe=8, vs_average=2.0, best_quarter=0.5, above_200d=-0.1, debt=0.8))
    assert [w["kind"] for w in lt.warnings(r)] == ["peak", "oneq", "trend", "debt"]
    r["industry"], r["pe"] = lt.FINANCIALS, 50
    assert [w["kind"] for w in lt.warnings(r)] == ["costly", "oneq", "trend"]
    calm = pd.Series(dict(industry="Power", pe=20, vs_average=1.1, best_quarter=0.3, above_200d=0.1, debt=np.nan))
    assert lt.warnings(calm) == []


def test_price_line_ends_on_the_latest_price():
    h = pd.Series(np.arange(1.0, 6001), pd.bdate_range("2004-01-01", periods=6000).strftime("%Y-%m-%d"))
    line = lt.price_line(h)
    assert line["since"] == "2004" and line["times"] == 6000 and line["points"][-1] == 6000 and len(line["points"]) <= 90


def owners(**last) -> pd.DataFrame:
    """Five flat quarters for A-D, then changes to the last one: owners(A={"fii": 2})."""
    ends = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    base = dict(promoter=50.0, fii=20.0, dii=10.0, public=20.0)
    return pd.DataFrame([dict(symbol=s, quarter=q, **{k: v + (last.get(s, {}).get(k, 0) if q == ends[-1] else 0)
                                                      for k, v in base.items()}) for s in "ABCD" for q in ends])


def test_ownership_nudges_the_score():
    plain, _ = lt.rank(inputs())
    moved, _ = lt.rank(inputs(owners=owners(B=dict(fii=1, dii=0.5, public=-1.5), C=dict(fii=5, public=-5),
                                            D=dict(promoter=-6, dii=6))))
    assert (moved.score - plain.score).round(6).to_dict() == {"A": 0, "B": 3, "C": 0, "D": -5}
    assert moved.fii_year["B"] == 1 and moved.owners["B"]["fii"][-1] == 21 and len(moved.owners["B"]["fii"]) == 12
    assert [w["kind"] for w in lt.warnings(moved.loc["D"])][-1] == "promoter"
    assert "fell 6.0 points" in lt.warnings(moved.loc["D"])[-1]["text"]
    assert "promoter" not in [w["kind"] for w in lt.warnings(moved.loc["B"])]


def test_a_company_that_has_not_reported_gets_no_changes():
    o = owners()
    table = lt.ownership(o[~((o.symbol == "A") & (o.quarter == "2026-09-30"))], list("ABCD"))
    assert np.isnan(table.fii_quarter["A"]) and table.owners["A"] is None and table.owner_points["A"] == 0


def test_quarter_labels():
    assert [lt.quarter_end(q) for q in ("Q1FY27", "Q2FY27", "Q3FY27", "Q4FY27")] == [
        "2026-06-30", "2026-09-30", "2026-12-31", "2027-03-31"]


def test_latest_is_empty_until_refreshed():
    init_db()
    assert lt.latest() is None
    with _raw_connection() as con:
        con.execute("INSERT INTO long_term_ideas VALUES ('2026-12-24', ?)", (json.dumps({"ideas": []}),))
        con.commit()
    assert lt.latest() == {"ideas": []}


def test_ui_page_is_always_rechecked_but_assets_are_kept(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.oipulse.main import _UiFiles
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("page")
    (tmp_path / "assets" / "a-1.js").write_text("1")
    app = FastAPI()
    app.mount("/", _UiFiles(directory=str(tmp_path), html=True))
    web = TestClient(app)
    assert web.get("/").headers["cache-control"] == "no-cache"
    assert "immutable" in web.get("/assets/a-1.js").headers["cache-control"]
