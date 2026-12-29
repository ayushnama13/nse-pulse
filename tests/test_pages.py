"""Home and Company page data."""

import pytest

from src.screener import long_term as lt
from src.screener import pages


@pytest.fixture
def con(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import contextmanager
    db = sqlite3.connect(tmp_path / "t.db")
    db.executescript("""
        CREATE TABLE equity_adjusted_eod(date TEXT, symbol TEXT, adj_close REAL, PRIMARY KEY(date, symbol));
        CREATE TABLE financials_annual(symbol, fiscal_year INT, is_consolidated INT, revenue_cr, pat_cr);
        CREATE TABLE financials_quarterly(symbol, quarter_end_date, is_consolidated INT, revenue_cr, pat_cr);
        CREATE TABLE corporate_actions(symbol, action_type, description, ex_date);""")

    @contextmanager
    def same():
        yield db
    monkeypatch.setattr(pages, "_raw_connection", same)
    return db


def test_axis_has_month_ends_week_ends_and_the_day_a_year_ago():
    ax = pages.axis(["2020-01-30", "2020-01-31", "2020-02-03", "2025-12-23", "2025-12-24", "2025-12-26", "2026-12-23", "2026-12-24"])
    assert ax["month"] == ["2020-01-31", "2020-02-03", "2025-12-26", "2026-12-24"]
    assert ax["week"] == ["2025-12-24", "2025-12-26", "2026-12-24"]


def test_lines_start_on_the_first_day_and_give_the_year_change(con):
    rows = [("2025-12-01", "A", 50), ("2025-12-24", "A", 100), ("2026-06-30", "A", 90), ("2026-12-24", "A", 125),
            ("2026-06-30", "NEW", 10), ("2026-12-24", "NEW", 12)]
    con.executemany("INSERT INTO equity_adjusted_eod VALUES (?,?,?)", rows)
    assert pages.refresh_lines() == 2 == pages.refresh_lines()
    got = pages.lines(con, ["A", "NEW", "NOPE"])
    assert set(got) == {"A", "NEW"} and got["A"]["first"] == ["2025-12-01", 50]
    assert got["NEW"]["month"] == [["2026-06-30", 10], ["2026-12-24", 12]]
    assert pages.year_change(got["A"], "2026-12-24") == 25.0 and pages.year_change(got["NEW"], "2026-12-24") is None


def test_results_prefer_group_accounts_and_need_every_quarter(con):
    con.executemany("INSERT INTO financials_annual VALUES ('A',?,?,?,?)", [(2026, 0, 100, 10), (2026, 1, 200, 20)])
    ends = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
    con.executemany("INSERT INTO financials_quarterly VALUES ('A',?,1,?,?)", [(e, 50 if i < 4 else 60, 5 if i < 4 else 8) for i, e in enumerate(ends)])
    r = pages.results(con, "A")
    assert r["years"] == [{"year": 2026, "sales": 200, "profit": 20}]
    assert (r["ttm_profit"], r["ttm_is_newer"], r["sales_growth"], r["quarter_growth"]) == (32, True, 20.0, 60.0)
    con.execute("DELETE FROM financials_quarterly WHERE quarter_end_date='2026-03-31'")
    r = pages.results(con, "A")
    assert r["ttm_profit"] is None and r["sales_growth"] is None and r["quarter_growth"] is None


def test_dividends_are_per_share_as_it_is_today(con):
    con.executemany("INSERT INTO corporate_actions VALUES ('A',?,?,?)", [
        ("DIVIDEND", "Dividend - Rs 10 Per Share", "2026-03-02"), ("BONUS", "Bonus 1:1", "2026-06-01"),
        ("DIVIDEND", "Interim Dividend - Rs 3 Per Share", "2026-09-01"), ("DIVIDEND", "Dividend - Rs 3 Per Share", "2026-09-01"),
        ("DIVIDEND", "Dividend - Rs 9 Per Share", "2024-01-01"), ("DIVIDEND", "Dividend - Rs 9 Per Share", "2027-01-20")])
    assert pages.dividends(con, "A", "2026-12-24") == [{"date": "2026-09-01", "amount": 3.0}, {"date": "2026-03-02", "amount": 5.0}]


def test_short_name():
    assert [lt.short_name(n) for n in ("Yes Bank Limited", "SAGILITY LIMITED", "Limitless  Foods Ltd.")] == ["Yes Bank", "SAGILITY", "Limitless Foods"]
