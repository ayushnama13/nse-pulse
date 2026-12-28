"""Symbol changes, and checking corporate actions against prices."""
from datetime import date, timedelta

import numpy as np
import pytest
from sqlalchemy import select

from src.preprocess.action_check import check
from src.scrapers.action_parse import parse_terms
from src.storage import symbol_history as sh
from src.storage.database import init_db, session_scope, upsert_records
from src.storage.models import BhavcopyEOD

CHANGES = [("SESAGOA", "SSLT", date(2013, 9, 18)), ("SSLT", "VEDL", date(2015, 4, 21)),
           ("OLD", "NEW", date(2010, 1, 5)), ("A", "B", date(2012, 1, 1)), ("B", "A", date(2014, 1, 1))]


def test_symbol_follows_every_later_change():
    m = sh.SymbolMap(CHANGES)
    assert m.current("SESAGOA", date(2005, 1, 3)) == "VEDL"
    assert m.current("SSLT", date(2014, 1, 1)) == "VEDL"
    assert m.current("VEDL", date(2020, 1, 1)) == "VEDL"


def test_symbol_reused_later_belongs_to_the_new_company():
    m = sh.SymbolMap(CHANGES)
    assert m.current("OLD", date(2010, 1, 4)) == "NEW"
    assert m.current("OLD", date(2010, 1, 5)) == "OLD"  # the change has taken effect


def test_symbol_changed_there_and_back_ends():
    assert sh.SymbolMap(CHANGES).current("A", date(2011, 1, 1)) in {"A", "B"}


def test_nse_list_parsing():
    text = "NAME,OLD,NEW,DATE\n Infosys Ltd,INFOSYSTCH,INFY,29-JUN-2011\nbroken\n"
    assert sh.parse(text) == [("INFOSYSTCH", "INFY", date(2011, 6, 29))]


def test_stored_prices_move_to_the_new_symbol():
    init_db()
    row = {"series": "EQ", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}
    upsert_records(BhavcopyEOD, [{"date": date(2010, 1, 4), "symbol": "OLD", **row},
                                 {"date": date(2010, 1, 5), "symbol": "NEW", **row},
                                 {"date": date(2010, 1, 6), "symbol": "OLD", **row}])  # a different company
    assert sh.apply_to_prices(CHANGES) == 1
    assert sh.apply_to_prices(CHANGES) == 0
    with session_scope() as s:
        got = s.execute(select(BhavcopyEOD.date, BhavcopyEOD.symbol).order_by(BhavcopyEOD.date)).all()
    assert [r[1] for r in got] == ["NEW", "NEW", "OLD"]


START = date(2010, 1, 1)


def _prices(jump_at: int | None, ratio: float = 1.0, n: int = 60):
    close = 100 + np.sin(np.arange(n)) * 1.5
    if jump_at is not None:
        close[jump_at:] *= ratio
    day = np.datetime64(START, "D").astype(np.int64) + np.arange(n)
    return day, close * 1.002, close


def _event(text, kind, at):
    return {"action_type": kind, "description": text, "ex_date": START + timedelta(days=at)}


def test_split_on_the_right_day_is_kept():
    events, jumps = check([_event("10:1", "SPLIT", 30)], *_prices(30, 0.1))
    assert events == [_event("10:1", "SPLIT", 30)] and not jumps


def test_misdated_split_moves_to_the_day_the_price_changed():
    events, jumps = check([_event("10:1", "SPLIT", 25)], *_prices(30, 0.1))
    assert events[0]["ex_date"] == START + timedelta(days=30) and not jumps


def test_split_that_never_happened_is_not_applied():
    events, jumps = check([_event("10:1", "SPLIT", 30)], *_prices(None))
    assert events[0]["action_type"] == "UNCONFIRMED" and not jumps


def test_repeated_entry_is_applied_once():
    events, _ = check([_event("Bonus 1:1", "BONUS", 28), _event("Bonus 1:1", "DIVIDEND", 30)], *_prices(30, 0.5))
    assert sorted(e["action_type"] for e in events) in (["BONUS", "UNCONFIRMED"], ["DIVIDEND", "UNCONFIRMED"])


def test_dividend_survives_an_unconfirmed_bonus():
    events, _ = check([_event("Div-Rs 5/Bonus 1:1", "DIVIDEND", 30)], *_prices(None))
    terms = parse_terms(events[0]["description"], events[0]["action_type"])
    assert (terms.dividend, terms.shares) == (5, 1)


def test_split_and_bonus_on_one_day_are_judged_together():
    given = [_event("Bonus 4:1", "BONUS", 30), _event("Face Value Split From Rs 2 To Re 1", "SPLIT", 30)]
    events, jumps = check(given, *_prices(30, 0.1))
    assert events == given and not jumps


def test_missing_split_is_reported():
    _, jumps = check([], *_prices(30, 0.2))
    assert [(j["ex_date"], round(j["ratio"], 1)) for j in jumps] == [(START + timedelta(days=30), 0.2)]


def test_demerger_factor_comes_from_the_price():
    events, jumps = check([_event("Scheme Of Demerger", "OTHER", 30)], *_prices(30, 0.62))
    assert events[0]["action_type"] == "DEMERGER" and not jumps
    factor = float(events[0]["description"].split("price factor ")[1].rstrip(")"))
    assert factor == pytest.approx(0.62, abs=0.03)


def test_meeting_without_a_price_move_stays_as_it_is():
    events, _ = check([_event("Scheme Of Arrangement", "OTHER", 30)], *_prices(None))
    assert events == [_event("Scheme Of Arrangement", "OTHER", 30)]


def test_special_dividend_and_rights_are_not_reported_as_missing_splits():
    events, jumps = check([_event("Special Dividend - Rs 60 Per Share", "DIVIDEND", 30)], *_prices(30, 0.4))
    assert events[0]["action_type"] == "DIVIDEND" and not jumps
    events, jumps = check([_event("Rights 1:1 @ Premium Rs 5/-", "RIGHTS", 30)], *_prices(30, 0.6))
    assert "price factor" in events[0]["description"] and not jumps
    # Checking its own output again changes nothing.
    assert check(events, *_prices(30, 0.6)) == (events, [])
