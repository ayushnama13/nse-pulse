"""Corporate actions: the result must not depend on the order NSE returns rows in."""
import itertools
from datetime import date

from scripts import seed_actions
from src.storage.database import init_db


def _item(subject, ex, face):
    return {"symbol": "ZZTEST", "subject": subject, "exDate": ex, "recDate": ex, "faceVal": face}


def test_repeated_dividend_counts_once_in_any_order():
    init_db()
    items = [_item("Dividend - Re 0.60 Per Share", "27-Aug-2024", "2"),
             _item("Interim Dividend - Re 0.60 Per Share", "27-Aug-2024", "2"),
             _item("Annual General Meeting/Dividend - 10%", "27-Aug-2020", "10")]
    for order in itertools.permutations(items):
        events, face = seed_actions.to_events(list(order), {"ZZTEST"})
        got = {e["ex_date"]: e["description"] for e in events["ZZTEST"]}
        assert got[date(2024, 8, 27)] == "Interim Dividend - Re 0.60 Per Share"
        assert face["ZZTEST"] == 2.0
