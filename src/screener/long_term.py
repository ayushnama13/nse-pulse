"""Long-term ideas: NIFTY 500 companies that pass safety checks, ranked on price, growth and trend.

`refresh()` works the list out once a day (it reads long price histories) and stores the result;
`latest()` returns the stored result. It is a starting point for research, not advice.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger

from ..preprocess._panel import _raw_connection

SHOWN = 30
MIN_DAILY_TURNOVER = 5e7        # Rs 5 crore, median of about six months
FINANCIALS = "Financial Services"  # cash flow and debt checks do not suit lenders

# Who owns the company. In our December 2026 test (NIFTY 500, 2023-2026) FII or DII buying on its own said
# nothing about the next six months; both buying in one quarter was followed by about +2%. A quarterly fall of
# 5+ points in the promoters' stake (all liquid stocks, 2021-2026) was followed by weak returns. So ownership
# only nudges the score.
OWNERS = ["promoter", "fii", "dii", "public"]
BOTH_BUYING = 0.5               # points of the company, each, in the latest quarter
BOTH_BUYING_SCORE = 3
PROMOTER_DROP = -5.0            # points, in any one of the last four quarters
PROMOTER_DROP_SCORE = -5

_TABLE = "CREATE TABLE IF NOT EXISTS long_term_ideas(as_of TEXT PRIMARY KEY, payload TEXT NOT NULL)"

# Why each checked company passed or failed, for its own page.
CHECKS_TABLE = "CREATE TABLE IF NOT EXISTS company_checks(symbol TEXT PRIMARY KEY, payload TEXT NOT NULL)"

# Return over the next 12 months: the rule's top 20, and the average of the stocks it chose from.
# Tested in December 2026 on annual results only, with that day's NIFTY 500 members.
TRACK = [
    ("Nov 2022", 31.9, 21.9), ("Feb 2023", 107.5, 68.9), ("May 2023", 124.0, 70.2), ("Aug 2023", 91.6, 60.9),
    ("Nov 2023", 70.5, 50.3), ("Feb 2024", 10.9, 8.3), ("May 2024", -3.6, 0.2), ("Aug 2024", -8.4, -5.3),
    ("Nov 2024", 1.5, 4.7), ("Feb 2025", 24.4, 12.0), ("May 2025", 15.4, 17.3), ("Aug 2025", 35.2, 13.4),
    ("Nov 2025", 12.7, 4.2),
]


@dataclass
class Inputs:
    """One row per company (index = symbol) unless noted."""
    prices: pd.DataFrame          # adjusted closes, rows = trading days, oldest first
    turnover: pd.Series           # median daily turnover, rupees
    close: pd.Series              # latest price as traded
    market_cap: pd.Series         # Rs crore
    industry: pd.Series
    pledge: pd.Series             # % of the promoters' shares that is pledged
    annual: pd.DataFrame          # MultiIndex (fiscal_year, symbol)
    profit_q: pd.DataFrame        # columns = quarter end dates, oldest first
    revenue_q: pd.DataFrame
    fiscal_year: int              # latest year whose accounts are expected to be out
    owners: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=["symbol", "quarter", *OWNERS]))
    names: pd.Series = field(default_factory=lambda: pd.Series(dtype=object))


def fiscal_year_out(day: pd.Timestamp) -> int:
    """Accounts for the year to March are treated as known from August."""
    return day.year if day.month >= 8 else day.year - 1


def short_name(name: str) -> str:
    return " ".join(re.sub(r"\s+(limited|ltd\.?)(?=\s|$)", "", str(name), flags=re.I).split())


def _last_quarters(profit_q: pd.DataFrame, n: int = 8) -> Optional[list]:
    """The latest n consecutive quarter ends that most companies have reported."""
    reported = profit_q.notna().mean()
    done = [c for c in profit_q.columns if reported[c] >= 0.6]
    if len(done) < n:
        return None
    last = done[-n:]
    months = pd.PeriodIndex(pd.to_datetime(last), freq="Q")
    return last if (months[-1] - months[0]).n == n - 1 else None


def quarter_end(label: str) -> str:
    """"Q2FY27" -> "2026-09-30"."""
    q, year = int(label[1]), 2000 + int(label[4:])
    return f"{year if q == 4 else year - 1}-{('06-30', '09-30', '12-31', '03-31')[q - 1]}"


def ownership(owners: pd.DataFrame, symbols: list[str]) -> pd.DataFrame:
    """Per company: holdings by quarter, changes in the latest quarter and over a year, and score points.

    Companies that have not reported the latest quarter get no changes, so old news is not shown as new."""
    out = pd.DataFrame(index=symbols)
    out["owner_points"] = 0.0
    mine = owners[owners.symbol.isin(symbols)]
    wide = {k: mine.pivot(index="symbol", columns="quarter", values=k).reindex(symbols).astype(float) for k in OWNERS}
    done = [q for q in wide["fii"].columns if wide["fii"][q].notna().mean() >= 0.6]
    if not done:
        for k in OWNERS:
            out[f"{k}_quarter"] = out[f"{k}_year"] = np.nan
        out["promoter_worst"] = np.nan
        out["both_buying"] = False
        out["owners"] = None
        return out
    ends = [str(p.end_time.date()) for p in pd.period_range(end=pd.Period(done[-1], freq="Q"), periods=12, freq="Q")]
    wide = {k: w.reindex(columns=ends) for k, w in wide.items()}
    for k, w in wide.items():
        out[f"{k}_quarter"] = w[ends[-1]] - w[ends[-2]]
        out[f"{k}_year"] = w[ends[-1]] - w[ends[-5]]
    out["promoter_worst"] = wide["promoter"].diff(axis=1).iloc[:, -4:].min(axis=1)
    out["both_buying"] = (out.fii_quarter >= BOTH_BUYING) & (out.dii_quarter >= BOTH_BUYING)
    out["owner_points"] += BOTH_BUYING_SCORE * out.both_buying
    out["owner_points"] += PROMOTER_DROP_SCORE * (out.promoter_worst <= PROMOTER_DROP)
    out["owners"] = [{"quarters": ends, **{k: [_number(v, 1) for v in wide[k].loc[s]] for k in OWNERS}}
                     if np.isfinite(wide["fii"].loc[s, ends[-1]]) else None for s in symbols]
    return out


def rank(d: Inputs) -> tuple[pd.DataFrame, dict[str, int]]:
    """Every company that passes the checks, best first, and how many were checked and passed."""
    now = d.prices.ffill(limit=10).iloc[-1]
    held = d.prices.ffill()
    universe = [s for s in d.prices.columns if now[s] > 0 and d.turnover.get(s, 0) > MIN_DAILY_TURNOVER]
    ind = d.industry.reindex(universe).fillna("Not classified")
    lender = ind == FINANCIALS

    def years(col: str, n: int) -> pd.DataFrame:
        out = {}
        for i in range(n):
            y = d.fiscal_year - i
            known = y in d.annual.index.get_level_values(0)
            out[y] = d.annual[col].xs(y).reindex(universe) if known else pd.Series(np.nan, index=universe)
        return pd.DataFrame(out)

    quarters = _last_quarters(d.profit_q)
    if quarters is None:
        raise ValueError("long-term ideas need eight consecutive quarters of results")
    pq, rq = d.profit_q.reindex(universe)[quarters], d.revenue_q.reindex(universe)[quarters]
    ttm = pq.iloc[:, 4:].sum(axis=1, min_count=4)
    before = pq.iloc[:, :4].sum(axis=1, min_count=4)
    sales = rq.iloc[:, 4:].sum(axis=1, min_count=4) / rq.iloc[:, :4].sum(axis=1, min_count=4) - 1
    latest, year_ago = pq.iloc[:, 7], pq.iloc[:, 3]

    profit, roe, cash = years("pat_cr", 5), years("roe", 3), years("cfo_cr", 3)
    x = pd.DataFrame(index=universe)
    x["industry"] = ind
    x["ttm"] = ttm
    x["earn_yield"] = ttm / d.market_cap.reindex(universe)
    x["profit_growth"] = (ttm / before - 1).where(before > 0).clip(-1, 3)
    x["sales_growth"] = sales
    x["quarter_growth"] = (latest / year_ago - 1).where(year_ago > 0)
    x["roe"] = roe.mean(axis=1)
    x["debt"] = years("debt_to_equity", 1).iloc[:, 0]
    x["momentum"] = held.iloc[-22][universe] / held.iloc[-min(249, len(held))][universe] - 1
    a_year_ago = (pd.Timestamp(held.index[-1]) - pd.Timedelta(days=365)).date().isoformat()
    x["year_change"] = now[universe] / held.loc[:a_year_ago].tail(1).squeeze(axis=0).reindex(universe) - 1
    x["above_200d"] = now[universe] / held.tail(200)[universe].mean() - 1
    x["best_quarter"] = pq.iloc[:, 4:].max(axis=1) / ttm
    x["vs_average"] = ttm / profit.mean(axis=1)

    four = profit.iloc[:, :4]
    checks = pd.DataFrame({
        "profitable four years": (four > 0).all(axis=1) & four.notna().all(axis=1),
        "return on equity": x.roe >= 12,
        "profit turns into cash": (cash.sum(axis=1) >= 0.7 * profit.iloc[:, :3].sum(axis=1)) | lender,
        "debt": (x.debt.fillna(0) <= 1) | lender,
        "yearly profit rose": profit.iloc[:, 0] > profit.iloc[:, 1],
        "latest results rose": (x.profit_growth > 0) & (sales > 0) & (latest > year_ago),
        "pledged shares": d.pledge.reindex(universe).fillna(0) <= 10,
    })
    ok = x[checks.all(axis=1)].copy()
    ok["value"] = (ok.earn_yield.rank(pct=True) + ok.earn_yield.groupby(ok.industry).rank(pct=True)) / 2
    ok["growth"] = ok.profit_growth.rank(pct=True)
    ok["trend"] = (ok.momentum.rank(pct=True) + ok.above_200d.rank(pct=True)) / 2
    ok["score"] = ok[["value", "growth", "trend"]].mean(axis=1, skipna=False) * 100
    ok = ok.join(ownership(d.owners, universe))
    ok["score"] = (ok.score + ok.owner_points).clip(0, 100)
    ok["pe"] = 1 / ok.earn_yield
    ok["yearly_profit"] = [[*profit.loc[s].iloc[::-1], ok.ttm[s]] for s in ok.index]
    counts = {"checked": len(universe), "passed": len(ok), "shown": min(SHOWN, int(ok.score.notna().sum()))}
    ranked = ok.dropna(subset=["score"]).sort_values("score", ascending=False, kind="stable")
    ranked.attrs["failed"] = {s: [c for c in checks.columns if not checks.at[s, c]]
                              for s in universe if s not in ranked.index}
    return ranked, counts


def warnings(r: pd.Series) -> list[dict[str, str]]:
    """What to look into first. `r` is a row of `rank`'s result."""
    out = []
    lender = r.industry == FINANCIALS
    if r.pe < 12 and r.vs_average >= 1.4 and not lender:
        out.append(("peak", f"Low P/E on unusually high profit: {r.vs_average:.1f} times its 5-year average. "
                            "It may be near a peak."))
    if r.pe > 40:
        out.append(("costly", f"Expensive: the price is {r.pe:.0f} times yearly profit."))
    if r.best_quarter >= 0.385:
        out.append(("oneq", f"One quarter made {r.best_quarter * 100:.0f}% of the year's profit. "
                            "Check for a one-off gain or a seasonal business."))
    if r.above_200d < -0.02:
        out.append(("trend", f"Price is {-r.above_200d * 100:.0f}% below its 200-day average."))
    if not lender and r.debt > 0.6:
        out.append(("debt", f"Debt is {r.debt:.2f} times equity, near the upper end of what the screen allows."))
    fell = r.get("promoter_year", np.nan)
    if r.get("promoter_worst", 0) <= PROMOTER_DROP or r.get("promoter_quarter", 0) <= -1 or fell <= -2:
        latest = r.promoter_quarter <= -1 and not fell < r.promoter_quarter
        size, when = (r.promoter_quarter, "last quarter") if latest or not fell < 0 else (fell, "in a year")
        change = f"fell {-size:.1f} points {when}" if size < 0 else "fell sharply in one quarter this year"
        out.append(("promoter", f"The promoters' stake {change}. Find out whether they sold or new shares "
                                "were issued."))
    return [{"kind": k, "text": t} for k, t in out]


def price_line(history: pd.Series, points: int = 90) -> dict:
    """Month-end adjusted closes thinned to about `points`, always ending on the latest price."""
    month = history.groupby(history.index.str[:7]).last()
    step = max(1, -(-len(month) // points))
    line = month.iloc[::-1].iloc[::step].iloc[::-1]
    return {"since": history.index[0][:4], "times": float(history.iloc[-1] / history.iloc[0]),
            "points": [float(f"{v:.4g}") for v in line]}


def _number(v, digits: int = 2) -> Optional[float]:
    return None if v is None or not np.isfinite(v) else round(float(v), digits)


def _load(con) -> tuple[Inputs, str]:
    as_of = con.execute("SELECT max(date) FROM equity_adjusted_eod").fetchone()[0]
    if as_of is None:
        raise ValueError("no prices loaded")
    members = "SELECT symbol FROM index_membership WHERE index_name='NIFTY 500' AND as_of=" \
              "(SELECT max(as_of) FROM index_membership WHERE index_name='NIFTY 500')"
    symbols = [r[0] for r in con.execute(members)]
    since = (pd.Timestamp(as_of) - pd.Timedelta(days=400)).date().isoformat()
    recent = (pd.Timestamp(as_of) - pd.Timedelta(days=175)).date().isoformat()
    frame = lambda sql, *a: pd.read_sql_query(sql, con, params=a)
    px = frame(f"SELECT date, symbol, adj_close v FROM equity_adjusted_eod WHERE date>=? AND symbol IN ({members})", since)
    px = px.pivot(index="date", columns="symbol", values="v").sort_index().astype(float)
    raw = frame(f"SELECT date, symbol, close, turnover FROM bhavcopy_eod WHERE date>=? AND symbol IN ({members})", recent)
    by = raw.sort_values("date").groupby("symbol")

    annual = frame("""SELECT f.symbol, f.fiscal_year, f.pat_cr, k.cfo_cr, r.roe, r.debt_to_equity
        FROM financials_annual f LEFT JOIN cash_flow k USING(symbol, fiscal_year)
        LEFT JOIN ratios_annual r USING(symbol, fiscal_year)""").drop_duplicates(["symbol", "fiscal_year"])
    annual = annual.set_index(["fiscal_year", "symbol"]).apply(pd.to_numeric, errors="coerce")
    q = frame("SELECT symbol, quarter_end_date d, is_consolidated k, revenue_cr r, pat_cr p FROM financials_quarterly")
    q = q[q.symbol.isin(symbols)].sort_values("k").drop_duplicates(["symbol", "d"], keep="last")
    wide = lambda col: q.assign(v=pd.to_numeric(q[col], errors="coerce")).pivot(
        index="symbol", columns="d", values="v").reindex(symbols).sort_index(axis=1)
    owners = frame("SELECT symbol, quarter, promoter_pct promoter, fii_pct fii, dii_pct dii, public_pct public "
                   "FROM fd_shareholding").drop_duplicates(["symbol", "quarter"])
    owners["quarter"] = owners.quarter.map(quarter_end)
    one = lambda sql: frame(sql).drop_duplicates("symbol", keep="last").set_index("symbol").iloc[:, 0]
    return Inputs(
        prices=px, turnover=by.turnover.median().astype(float), close=by.close.last().astype(float),
        market_cap=pd.to_numeric(one("SELECT symbol, market_cap_cr FROM valuation_daily WHERE date="
                                     "(SELECT max(date) FROM valuation_daily)"), errors="coerce"),
        industry=one("SELECT symbol, industry FROM symbol_industry"),
        pledge=pd.to_numeric(one("SELECT symbol, pledged_pct_of_promoter FROM promoter_pledge ORDER BY as_of"),
                             errors="coerce"),
        owners=owners, annual=annual, profit_q=wide("p"), revenue_q=wide("r"),
        fiscal_year=fiscal_year_out(pd.Timestamp(as_of)), names=one("SELECT symbol, name FROM companies")), as_of


def refresh() -> int:
    """Work out today's list and store it. Returns the number of companies on it."""
    with _raw_connection() as pooled:
        con = pooled.driver_connection  # the plain sqlite3 connection, which pandas supports
        d, as_of = _load(con)
        ranked, counts = rank(d)
        top = ranked.head(SHOWN)
        marks = ",".join("?" * len(top))
        old = pd.read_sql_query(f"SELECT symbol, date, adj_close v FROM equity_adjusted_eod WHERE symbol IN ({marks})",
                                con, params=list(top.index))
        lines = {s: price_line(g.set_index("date").v.sort_index().astype(float)) for s, g in old.groupby("symbol")}
        ideas = []
        for s, r in top.iterrows():
            ideas.append({
                "symbol": s, "name": short_name(d.names.get(s, s)), "industry": r.industry, "price": _number(d.close.get(s)),
                "market_cap": _number(d.market_cap.get(s), 0), "score": _number(r.score, 1),
                "value": _number(r.value * 100, 1), "growth": _number(r.growth * 100, 1),
                "trend": _number(r.trend * 100, 1), "pe": _number(r.pe, 1),
                "sales_growth": _number(r.sales_growth * 100, 1),
                "quarter_growth": _number(r.quarter_growth * 100, 1), "roe": _number(r.roe, 1),
                "debt": None if r.industry == FINANCIALS else _number(r.debt),
                "year_change": _number(r.year_change * 100, 1),
                "yearly_profit": [_number(v, 0) for v in r.yearly_profit],
                "owners": r.owners if isinstance(r.owners, dict) else None, "owner_points": _number(r.owner_points, 0),
                "both_buying": bool(r.both_buying),
                **{f"{k}_{t}": _number(r[f"{k}_{t}"], 1) for k in OWNERS for t in ("quarter", "year")},
                "first_year": d.fiscal_year - 4, "warnings": warnings(r), "line": lines[s]})
        payload = {"as_of": as_of, **counts, "ideas": ideas,
                   "track": [{"start": a, "rule": b, "pool": c} for a, b, c in TRACK]}
        con.execute(_TABLE)
        con.execute("DELETE FROM long_term_ideas")
        con.execute("INSERT INTO long_term_ideas VALUES (?,?)", (as_of, json.dumps(payload, allow_nan=False)))
        checks = {s: {"failed": why} for s, why in ranked.attrs["failed"].items()}
        for n, (s, r) in enumerate(ranked.iterrows(), 1):
            checks[s] = {"rank": n, "of": len(ranked), "score": _number(r.score, 1), "owner_points": _number(r.owner_points, 0),
                         **{k: _number(r[k] * 100, 1) for k in ("value", "growth", "trend")}, "warnings": warnings(r)}
        con.execute(CHECKS_TABLE)
        con.execute("DELETE FROM company_checks")
        con.executemany("INSERT INTO company_checks VALUES (?,?)",
                        [(s, json.dumps(c, allow_nan=False)) for s, c in checks.items()])
        con.commit()
    logger.info("long-term ideas: {} checked, {} passed, {} shown", *counts.values())
    return len(ideas)


def latest() -> Optional[dict]:
    with _raw_connection() as con:
        con.execute(_TABLE)
        row = con.execute("SELECT payload FROM long_term_ideas ORDER BY as_of DESC LIMIT 1").fetchone()
    return json.loads(row[0]) if row else None
