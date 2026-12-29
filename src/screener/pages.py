"""What the Home and Company pages show, each in one quick answer.

Price tables are ordered by date, so one company's full history is slow to read. `refresh_lines()`
stores a thinned line per company once a day and the pages read that.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from typing import Any, Optional

import numpy as np
import pandas as pd
from loguru import logger

from ..preprocess._panel import _raw_connection
from ..scrapers.action_parse import parse_terms
from . import long_term as lt

SECTORS = {
    "NIFTY IT": "IT", "NIFTY FMCG": "FMCG", "NIFTY REALTY": "Realty", "NIFTY AUTO": "Auto", "NIFTY PHARMA": "Pharma",
    "NIFTY MEDIA": "Media", "NIFTY ENERGY": "Energy", "NIFTY FINANCIAL SERVICES": "Financials",
    "NIFTY PSU BANK": "PSU banks", "NIFTY METAL": "Metals", "NIFTY BANK": "Banks"}
_LINES = "CREATE TABLE IF NOT EXISTS price_lines(symbol TEXT PRIMARY KEY, payload TEXT NOT NULL)"
_AXIS = ""   # the row holding the dates that every other row's prices line up with
_HOME_TTL = 300
_home: dict[str, Any] = {}


def year_before(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=365)).isoformat()


def axis(days: list[str]) -> dict[str, list[str]]:
    """Month ends for the whole history, and week ends for five years. `days` are trading days, oldest first."""
    since = (date.fromisoformat(days[-1]) - timedelta(days=5 * 365 + 7)).isoformat()
    recent = [d for d in days if d >= since]
    weeks = {date.fromisoformat(d).isocalendar()[:2]: d for d in recent}.values()
    a_year_ago = [d for d in recent if d <= year_before(days[-1])][-1:]
    return {"month": sorted({d[:7]: d for d in days}.values()), "week": sorted({*weeks, *a_year_ago})}


def refresh_lines() -> int:
    """Store every company's line. Rebuilt in full because a split or dividend changes older prices too."""
    with _raw_connection() as con:
        days = [r[0] for r in con.execute("SELECT DISTINCT date FROM equity_adjusted_eod ORDER BY date")]
        if not days:
            return 0
        ax = axis(days)
        at = {k: {d: i for i, d in enumerate(v)} for k, v in ax.items()}
        out: dict[str, dict] = {}
        for d in sorted({*ax["month"], *ax["week"]}):
            for symbol, close in con.execute("SELECT symbol, adj_close FROM equity_adjusted_eod WHERE date=?", (d,)):
                if close is None:
                    continue
                row = out.setdefault(symbol, {k: [None] * len(v) for k, v in ax.items()})
                for k in ax:
                    if d in at[k]:
                        row[k][at[k][d]] = float(f"{close:.5g}")
        for symbol, d in con.execute("SELECT symbol, min(date) FROM equity_adjusted_eod GROUP BY symbol").fetchall():
            if symbol in out:
                first = con.execute("SELECT adj_close FROM equity_adjusted_eod WHERE date=? AND symbol=?", (d, symbol))
                out[symbol]["first"] = [d, first.fetchone()[0]]
        con.execute(_LINES)
        con.execute("DELETE FROM price_lines")
        con.executemany("INSERT INTO price_lines VALUES (?,?)",
                        [(_AXIS, json.dumps(ax)), *((s, json.dumps(r)) for s, r in out.items())])
        con.commit()
    logger.info("price lines: {} companies, {} month ends, {} week ends", len(out), len(ax["month"]), len(ax["week"]))
    return len(out)


def lines(con, symbols: list[str]) -> dict[str, dict]:
    """{symbol: {"month": [[date, price]], "week": [...], "first": [date, price]}}"""
    con.execute(_LINES)
    marks = ",".join("?" * (len(symbols) + 1))
    rows = {s: json.loads(p) for s, p in
            con.execute(f"SELECT symbol, payload FROM price_lines WHERE symbol IN ({marks})", [_AXIS, *symbols])}
    ax = rows.pop(_AXIS, None)
    return {s: {**{k: [[d, v] for d, v in zip(ax[k], r[k]) if v is not None] for k in ax}, "first": r.get("first")}
            for s, r in rows.items()} if ax else {}


def year_change(line: Optional[dict], as_of: str) -> Optional[float]:
    """Percent over 12 months, dividends counted. None for companies listed more recently."""
    week = (line or {}).get("week") or []
    before = [v for d, v in week if d <= year_before(as_of)]
    return round((week[-1][1] / before[-1] - 1) * 100, 1) if before else None


def _all(con, sql: str, *args) -> list[dict]:
    cur = con.execute(sql, args)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _float(v) -> Optional[float]:
    try:
        return float(v) if v is not None and np.isfinite(float(v)) else None
    except (TypeError, ValueError):
        return None


def results(con, symbol: str) -> dict[str, Any]:
    """Yearly and quarterly sales and profit in Rs crore, oldest first; group accounts where there are any."""
    def pick(table: str, key: str) -> list[dict]:
        rows = _all(con, f"SELECT {key} k, revenue_cr sales, pat_cr profit FROM {table} WHERE symbol=? "
                         "AND pat_cr IS NOT NULL ORDER BY k, is_consolidated", symbol)
        best = {r["k"]: {"k": r["k"], "sales": _float(r["sales"]), "profit": _float(r["profit"])} for r in rows}
        return list(best.values())

    years, quarters = pick("financials_annual", "fiscal_year"), pick("financials_quarterly", "quarter_end_date")
    last = [pd.Period(q["k"], freq="Q") for q in quarters[-8:]]
    row = lambda n: len(last) >= n and (last[-1] - last[-n]).n == n - 1  # noqa: E731  no quarter missing
    now, then = quarters[-4:], quarters[-8:-4]
    total = lambda qs, k: sum(q[k] for q in qs) if all(q[k] is not None for q in qs) else None  # noqa: E731
    ttm = total(now, "profit") if row(4) else None
    sales = [total(now, "sales"), total(then, "sales")] if row(8) else [None, None]
    newer = ttm is not None and (not years or quarters[-1]["k"] > f"{years[-1]['k']}-03-31")
    ago = quarters[-5]["profit"] if row(5) else None
    return {
        "years": [{"year": y["k"], "sales": y["sales"], "profit": y["profit"]} for y in years[-12:]],
        "quarters": [{"end": q["k"], "sales": q["sales"], "profit": q["profit"]} for q in quarters[-12:]],
        "ttm_profit": ttm, "ttm_is_newer": newer,
        "sales_growth": round((sales[0] / sales[1] - 1) * 100, 1) if sales[0] is not None and (sales[1] or 0) > 0 else None,
        "quarter_growth": round((quarters[-1]["profit"] / ago - 1) * 100, 1) if ago and ago > 0 else None,
    }


def dividends(con, symbol: str, as_of: str) -> list[dict]:
    """Dividends of the last 12 months per share as it is today (after any later split or bonus), newest first."""
    rows = _all(con, "SELECT substr(ex_date,1,10) day, action_type kind, description FROM corporate_actions "
                     "WHERE symbol=? AND ex_date>? AND ex_date<=? ORDER BY day DESC", symbol, year_before(as_of), as_of + "z")
    out, seen, shares = [], set(), 1.0
    for day in dict.fromkeys(r["day"] for r in rows):
        terms = [parse_terms(r["description"], r["kind"]) for r in rows if r["day"] == day]
        for t in terms:
            if t.dividend and (day, t.dividend) not in seen:
                seen.add((day, t.dividend))
                out.append({"date": day, "amount": round(t.dividend / shares, 2)})
        shares *= max((t.shares for t in terms), default=1.0)
    return out


def coming_up(con, symbol: str, as_of: str) -> list[dict]:
    meetings = _all(con, "SELECT substr(meeting_date,1,10) date, purpose what FROM board_meetings "
                         "WHERE symbol=? AND meeting_date>? ORDER BY 1", symbol, as_of + "z")
    actions = _all(con, "SELECT substr(ex_date,1,10) date, description what FROM corporate_actions "
                        "WHERE symbol=? AND ex_date>? ORDER BY 1", symbol, as_of + "z")
    rows = {(r["date"], r["what"]): r for r in [*meetings, *actions]}
    return sorted(rows.values(), key=lambda r: r["date"])[:4]


def _market_caps(con) -> dict[str, float]:
    return {s: v for s, v in con.execute("SELECT symbol, market_cap_cr FROM valuation_daily WHERE date="
                                         "(SELECT max(date) FROM valuation_daily)") if _float(v)}


def _ratios(con, symbol: str) -> tuple[Optional[float], Optional[float]]:
    """Average return on equity over three years, and the latest debt to equity."""
    rows = _all(con, "SELECT fiscal_year, roe, debt_to_equity FROM ratios_annual WHERE symbol=? "
                     "ORDER BY fiscal_year DESC LIMIT 3", symbol)
    roe = [v for v in (_float(r["roe"]) for r in rows) if v is not None]
    return (round(sum(roe) / len(roe), 1) if roe else None), (_float(rows[0]["debt_to_equity"]) if rows else None)


def company(symbol: str) -> Optional[dict]:
    """Everything on the Company page, or None when there are no prices for the symbol."""
    symbol = symbol.upper().strip()
    with _raw_connection() as con:
        as_of = con.execute("SELECT max(date) FROM bhavcopy_eod").fetchone()[0]
        line = lines(con, [symbol]).get(symbol)
        if not as_of or not line or not line["month"]:
            return None
        last_day = max(line["month"][-1][0], (line["week"] or line["month"])[-1][0])
        price = con.execute("SELECT close FROM bhavcopy_eod WHERE date=? AND symbol=?", (last_day, symbol)).fetchone()
        name = con.execute("SELECT name FROM companies WHERE symbol=?", (symbol,)).fetchone()
        industry = con.execute("SELECT industry FROM symbol_industry WHERE symbol=?", (symbol,)).fetchone()
        caps, res, (roe, debt) = _market_caps(con), results(con, symbol), _ratios(con, symbol)
        lender = bool(industry) and industry[0] == lt.FINANCIALS

        def pe(s: str, r: dict) -> Optional[float]:
            ok = caps.get(s) and (r["ttm_profit"] or 0) > 0
            return round(caps[s] / r["ttm_profit"], 1) if ok else None

        paid = dividends(con, symbol, as_of)
        price = _float(price[0]) if price else None
        peers = []
        if industry and caps.get(symbol):
            same = [s for s, in con.execute("SELECT symbol FROM symbol_industry WHERE industry=? AND symbol<>?",
                                            (industry[0], symbol)) if caps.get(s)]
            near = sorted(same, key=lambda s: abs(np.log(caps[s] / caps[symbol])))[:5]
            near_lines = lines(con, near)
            for s in sorted(near, key=lambda s: -caps[s]):
                r = results(con, s)
                peers.append({"symbol": s, "name": _name(con, s), "market_cap": round(caps[s]), "pe": pe(s, r),
                              "roe": _ratios(con, s)[0], "quarter_growth": r["quarter_growth"],
                              "year_change": year_change(near_lines.get(s), as_of)})
        held = pd.DataFrame(_all(con, "SELECT symbol, quarter, promoter_pct promoter, fii_pct fii, dii_pct dii, "
                                      "public_pct public FROM fd_shareholding WHERE symbol=?", symbol),
                            columns=["symbol", "quarter", *lt.OWNERS]).drop_duplicates(["symbol", "quarter"])
        held["quarter"] = held.quarter.map(lt.quarter_end)
        held = held[held.quarter <= as_of]  # a few companies file for the running quarter
        own = lt.ownership(held, [symbol]).iloc[0]
        holders = {lt.quarter_end(q): n for q, n in con.execute(
            "SELECT quarter, total_shareholders FROM fd_shareholding WHERE symbol=? AND total_shareholders>0", (symbol,)) if lt.quarter_end(q) <= as_of}
        con.execute(lt.CHECKS_TABLE)
        check = con.execute("SELECT payload FROM company_checks WHERE symbol=?", (symbol,)).fetchone()
        return {
            "symbol": symbol, "name": lt.short_name(name[0]) if name and name[0] else symbol,
            "industry": industry[0] if industry else None, "as_of": as_of, "last_traded": last_day, "price": price,
            "market_cap": caps.get(symbol), "year_change": year_change(line, as_of) if last_day == as_of else None,
            "line": line, "results": res, "lender": lender,
            "pe": pe(symbol, res), "roe": roe, "debt": None if lender else debt,
            "shareholders": holders[max(holders)] if holders else None,
            "dividends": paid, "dividend_yield": round(sum(d["amount"] for d in paid) / price * 100, 1) if paid and price else None,
            "owners": own.owners if isinstance(own.owners, dict) else None,
            **{f"{k}_{t}": lt._number(own[f"{k}_{t}"], 1) for k in lt.OWNERS for t in ("quarter", "year")},
            "check": json.loads(check[0]) if check else None, "coming_up": coming_up(con, symbol, as_of), "peers": peers,
            "news": _all(con, "SELECT title, link, source, substr(published_at,1,10) date FROM news_items "
                              "WHERE symbol=? ORDER BY published_at DESC LIMIT 5", symbol),
        }


def _name(con, symbol: str) -> str:
    row = con.execute("SELECT name FROM companies WHERE symbol=?", (symbol,)).fetchone()
    return lt.short_name(row[0]) if row and row[0] else symbol


def companies() -> list[list[str]]:
    """[symbol, name] of every listed company, for the search box."""
    with _raw_connection() as con:
        return [[s, lt.short_name(n or s)] for s, n in con.execute("SELECT symbol, name FROM companies ORDER BY symbol")]


def home() -> dict:
    """The market on the latest trading day."""
    if _home and time.monotonic() - _home["at"] < _HOME_TTL:
        return _home["data"]
    with _raw_connection() as con:
        history = con.execute("SELECT date, close FROM index_eod WHERE index_name='NIFTY 50' AND close>0 ORDER BY date").fetchall()
        if len(history) < 2:
            return {"as_of": None}
        as_of, before = history[-1][0], history[-2][0]
        month = list({d[:7]: [d, v] for d, v in history}.values())
        year = [[d, v] for d, v in history if d >= year_before(as_of)]
        moves = dict(con.execute("SELECT a.index_name, (a.close/b.close-1)*100 FROM index_eod a JOIN index_eod b "
                                 "ON b.index_name=a.index_name AND b.date=? WHERE a.date=? AND b.close>0", (before, as_of)))
        day, prev = [r[0] for r in con.execute(
            "SELECT DISTINCT date FROM equity_adjusted_eod ORDER BY date DESC LIMIT 2")] or [None, None]
        px = pd.DataFrame(con.execute(
            "SELECT a.symbol, (a.adj_close/b.adj_close-1)*100 FROM equity_adjusted_eod a JOIN equity_adjusted_eod b "
            "ON b.symbol=a.symbol AND b.date=? WHERE a.date=? AND b.adj_close>0 AND a.symbol IN (SELECT symbol FROM companies)",
            (prev, day)).fetchall(), columns=["symbol", "move"]).dropna()
        members = {r[0] for r in con.execute("SELECT symbol FROM index_membership WHERE index_name='NIFTY 500' AND as_of="
                                             "(SELECT max(as_of) FROM index_membership WHERE index_name='NIFTY 500')")}
        big = px[px.symbol.isin(members)]
        pick = lambda rows: [{"symbol": r.symbol, "name": _name(con, r.symbol), "move": round(r.move, 1)}  # noqa: E731
                             for r in rows.itertuples()]
        flows = {}
        for who in ("FII", "DII"):
            row = con.execute("SELECT date, net_value FROM fii_dii_daily WHERE category=? AND segment='CASH' "
                              "ORDER BY date DESC LIMIT 1", (who,)).fetchone()
            flows[who.lower()] = {"date": row[0], "net": _float(row[1])} if row else None
        vix = con.execute("SELECT date, close, pct_change FROM india_vix ORDER BY date DESC LIMIT 1").fetchone()
        data = {
            "as_of": as_of, "close": history[-1][1], "move": round((history[-1][1] / history[-2][1] - 1) * 100, 2),
            "month": month, "year": year,
            "sectors": sorted(({"name": n, "move": round(moves[i], 2)} for i, n in SECTORS.items() if moves.get(i) is not None),
                              key=lambda s: s["move"]),
            "stocks_day": day, "breadth": {"up": int((px.move > 0).sum()), "down": int((px.move < 0).sum()),
                                           "flat": int((px.move == 0).sum())},
            "up": pick(big[big.move > 0].nlargest(5, "move")), "down": pick(big[big.move < 0].nsmallest(5, "move")),
            **flows, "vix": {"date": vix[0], "close": _float(vix[1]), "move": _float(vix[2])} if vix else None,
            "news": _all(con, "SELECT title, link, source, substr(published_at,1,10) date FROM news_items "
                              "GROUP BY title ORDER BY max(published_at) DESC LIMIT 6"),
        }
    _home.update(at=time.monotonic(), data=data)
    return data
