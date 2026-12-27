import json
import sqlite3
from pathlib import Path

from src.scrapers.insider_trading import parse_filing
from src.scrapers.disclosure_loaders import (
    parse_sast,
    parse_shp_master,
    parse_shp_xbrl,
    quarter_label,
    upsert_rows,
)

FIXTURES = Path(__file__).parent / "fixtures" / "nse"


def _json(name):
    return json.loads((FIXTURES / name).read_text())


def test_insider_filing_yields_one_record_per_trade():
    filing = {"symbol": "STLNETWORK", "broadcastDateTime": "05-Aug-2026 18:01:02"}
    trades = parse_filing((FIXTURES / "pit_filing.xml").read_bytes(), filing)
    assert [(t["from_date"], t["no_of_shares"], t["value"], t["post_holding"]) for t in trades] == [
        ("2026-08-03", 10000, 247300.0, 60000), ("2026-08-05", 15000, 368400.0, 75000)]
    assert {(t["person_name"], t["transaction_type"], t["securities_type"]) for t in trades} == {
        ("Veena Jalan", "Buy", "Equity Shares")}
    assert trades[0]["broadcast_date"] == "2026-08-05"


def test_sast_and_shareholding_master_fixtures_parse():
    sast_rows = parse_sast(_json("sast.json"))
    master_rows = parse_shp_master(_json("shp_master.json"))
    assert len(sast_rows) > 0
    assert len(master_rows) > 0
    assert sast_rows[0]["disclosed_at"].startswith("2026-")
    assert master_rows[0]["as_of"].startswith("2026-")


def test_quarter_end_labels():
    assert quarter_label("31-Mar-2026") == "Q4FY26"
    assert quarter_label("30-Jun-2026") == "Q1FY27"
    assert quarter_label("30-Sep-2026") == "Q2FY27"
    assert quarter_label("31-Dec-2026") == "Q3FY27"


def test_pledge_xbrl_uses_promoter_and_total_contexts():
    parsed = parse_shp_xbrl((FIXTURES / "xbrl_shp_sample.xml").read_bytes())
    assert parsed["promoter_shares"] == 14908894
    assert parsed["total_shares"] == 25820600
    assert parsed["pledged_shares"] == 11217704
    assert 0 <= parsed["pledged_pct_of_total"] <= 100
    assert parsed["any_pledge"] is True


def test_upsert_is_idempotent():
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE rows (symbol TEXT, value INTEGER, PRIMARY KEY (symbol))")
    row = {"symbol": "ABC", "value": 1}
    upsert_rows(connection, "rows", [row], ("symbol",), ("value",))
    upsert_rows(connection, "rows", [row], ("symbol",), ("value",))
    assert connection.execute("SELECT COUNT(*) FROM rows").fetchone()[0] == 1
