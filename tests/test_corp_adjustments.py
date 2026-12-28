"""Reading corporate action wording, and the price factors that follow from it."""
import pytest

from src.preprocess.corporate_adjustments import _factor_for_action
from src.scrapers.action_parse import parse_terms


@pytest.mark.parametrize("text, kind, shares", [
    ("FV split from Rs.10 to Rs.1 - 10:1", "SPLIT", 10),
    ("10:1", "SPLIT", 10),
    ("1:1", "BONUS", 2),
    ("Fv Split Rs.10/- To Re.1/", "", 10),
    ("Fv Spl-Rs10tore1/Div-1.50", "", 10),
    ("Agm/Div-20%/Spl Rs10-Rs2", "", 5),
    ("Bonus 1:1 / Face Value Split From Rs.10/- To Re.1/-", "", 20),
    ("Div-Rs.4.20 Pr Sh/Bon 1:1", "", 2),
    (" Bonus 1:10", "", 1.1),
    ("Consolidation Of Equity Shares From Re 1 Per Share To Rs 10 Per Share", "", 0.1),
    ("Scheme Of Arrangement - Bonus Debentures 1:1", "", 1),
    ("Agm/Div Fin-85% + Spl-50%", "", 1),
    ("10:1", "UNCONFIRMED", 1),
])
def test_share_count_wording(text, kind, shares):
    assert parse_terms(text, kind).shares == pytest.approx(shares)


@pytest.mark.parametrize("text, rupees, percent", [
    ("Rs. 12.50 per share", 12.5, 0),
    ("Agm/Div-Rs.7/- Per Sh", 7, 0),
    ("1st Interim Dividend Rs 5", 5, 0),
    ("Fv Spl-Rs10tore1/Div-1.50", 1.5, 0),
    ("Dividend Final Rs 2.80 And Special Rs 1.65 Per Share", 4.45, 0),
    ("Special Dividend - Rs 416 Per Share/ Final Dividend - Rs 24 Per Share", 440, 0),
    ("Dividend-Rs.8.50 Per Share (Including Special Dividend Of Rs.2/- Per Share).", 8.5, 0),
    ("Agm/Div-145%+Spl Div-400%", 0, 545),
    ("Dividend declared", 0, 0),
    ("Agm/Div - Rs .50 Per Sh", 0.5, 0),
    ("Div-Int Re .50+Spl Re .50purpose Revised", 1, 0),
    ("Dividend - Re.50 Per Share", 0.5, 0),
    ("Dividend - Rs.50 Per Share", 50, 0),
    ("Dividend - Rs.0125 Per Share", 0.0125, 0),
    ("Rht1:5@Prem-Rs100/Div-Rs2bc Dates And Purpose Revised", 2, 0),
    ("Dividend Rs.1.80 Per Share And Rights 1:3 @ Premium Rs.30/- Per Share", 1.8, 0),
    ("Rght33:47@Prm.Rs3/Div-10%", 0, 10),
])
def test_dividend_wording(text, rupees, percent):
    t = parse_terms(text, "DIVIDEND")
    assert (t.dividend, t.dividend_pct) == (pytest.approx(rupees), percent)


def test_factors():
    assert _factor_for_action("SPLIT", "10:1", None) == pytest.approx(0.1)
    assert _factor_for_action("BONUS", "1:1", None) == 0.5
    # Rs 10 dividend on a Rs 100 prev close → factor = 1 - 10/100 = 0.9
    assert _factor_for_action("DIVIDEND", "Final dividend Rs. 10 per share", 100.0) == pytest.approx(0.9)
    assert _factor_for_action("DIVIDEND", "Div-Rs 10/Bonus 1:1", 100.0) == pytest.approx(0.45)
    assert _factor_for_action("DEMERGER", "Demerger (price factor 0.6250)", 100.0) == 0.625
    assert _factor_for_action("OTHER", "AGM", None) == 1.0
    assert _factor_for_action("DIVIDEND", "Dividend declared", None) == 1.0
