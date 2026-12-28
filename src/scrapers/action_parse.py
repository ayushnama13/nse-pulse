"""Read the share-count and cash terms out of NSE corporate action descriptions.

NSE's wording varies by decade: "Fv Spl-Rs10tore1/Div-1.50", "Agm/Div-145%+Spl Div-400%",
"Bonus 1:1 / Face Value Split From Rs.10/- To Re.1/-". One line may hold several events.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .dividend_parse import parse_dividend_per_share

_NUM = r"(\d+(?:\.\d+)?)"
_IS_SPLIT = re.compile(r"splt|split|sub[\s-]?div|consol|face\s*val|\bfv\b|\bspl[\s.-]*r[se]", re.I)
_FROM_TO = re.compile(_NUM + r"(?:\s*/)?[^\d%]{0,40}?to\s*(?:rs|re|inr|₹)?[\s.]*" + _NUM + r"(?:\s*/-?)?", re.I)
_RATIO = re.compile(_NUM + r"\s*:\s*" + _NUM)
_BONUS = re.compile(r"\bbon(?:us)?\b[^\d%]{0,30}?" + _NUM + r"\s*:\s*" + _NUM, re.I)
_NOT_SHARES = re.compile(r"\bdeb|ncd|ncrp|preference|warrant", re.I)
_PERCENT = re.compile(_NUM + r"\s*%")
_SPL_DASH = re.compile(r"\bspl[\s.-]*r[se][\s.]*" + _NUM + r"\s*-\s*r[se][\s.]*" + _NUM, re.I)  # "Spl Rs10-Rs2"
_BARE_AMOUNT = re.compile(r"\bdiv(?:idend)?\b[^\d%]{0,20}" + _NUM + r"(?!\d|\.\d|\s*(?:%|:|st\b|nd\b|rd\b|th\b))", re.I)
_IS_DIVIDEND = re.compile(r"(?:\b|int|fin|spl)div(?:idend|ided)?\b", re.I)
_PRICE_FACTOR = re.compile(r"price factor " + _NUM, re.I)


# "Rs .50", "Re.50" and "Rs.0125" are fractions of a rupee; "Rs.50" is fifty.
_FRACTION = re.compile(r"\b(r[se])(?:\s+\.(?=\d)|\.(?=0\d)|(?<=re)\.(?=\d\d\b))", re.I)
_RIGHTS = re.compile(r"\b(?:rights?|rgh?t|rht)\b.*?(?:/(?!-)|\band\b|$)|\b(?:rights?|rgh?t|rht)\d.*?(?:/(?!-)|$)", re.I)

# Added by preprocess/action_check.py to a dividend whose split or bonus the price never showed.
NO_SHARE_CHANGE = "(share change not seen in the price)"


@dataclass(frozen=True)
class Terms:
    split: float = 1.0              # shares after / shares before, from a split or consolidation
    bonus: float = 1.0              # the same for a bonus issue
    dividend: float = 0.0           # rupees per share
    dividend_pct: float = 0.0       # percent of face value, when no rupee amount is given
    face_before: float | None = None
    price_factor: float = 1.0       # demergers and rights: measured from the price itself

    @property
    def shares(self) -> float:
        return self.split * self.bonus


def parse_terms(description: str | None, action_type: str = "") -> Terms:
    text = description or ""
    kind = action_type.upper()
    if kind == "UNCONFIRMED":
        return Terms()
    m = _PRICE_FACTOR.search(text)
    if m or kind == "DEMERGER":
        return Terms(price_factor=float(m.group(1)) if m else 1.0)

    split = bonus = 1.0
    face_before = None
    m = _BONUS.search(text) or (_RATIO.search(text) if kind == "BONUS" else None)
    if m and not _NOT_SHARES.search(text) and float(m.group(2)) > 0:
        bonus = (float(m.group(1)) + float(m.group(2))) / float(m.group(2))
        text = text[:m.start()] + " " + text[m.end():]
    if kind == "SPLIT" or _IS_SPLIT.search(text):
        m = _FROM_TO.search(text) or _SPL_DASH.search(text)
        ratio = m or (_RATIO.search(text) if kind == "SPLIT" else None)
        if ratio and float(ratio.group(1)) > 0 and float(ratio.group(2)) > 0:
            split = float(ratio.group(1)) / float(ratio.group(2))
            face_before = float(ratio.group(1)) if m else None
            text = text[:ratio.start()] + " " + text[ratio.end():]

    dividend = percent = 0.0
    text = _FRACTION.sub(r"\1 0.", _RIGHTS.sub(" ", text))
    if kind == "DIVIDEND" or _IS_DIVIDEND.search(text):
        # "Special Dividend - Rs 416 Per Share/ Final Dividend - Rs 24" pays both.
        parts = [parse_dividend_per_share(p) for p in re.split(r"/(?!-)|&", text) if _IS_DIVIDEND.search(p)]
        parts = [p for p in parts if p]
        amount = sum(parts) if len(parts) > 1 else parse_dividend_per_share(text)
        if amount is None and _PERCENT.search(text):
            percent = sum(float(p) for p in _PERCENT.findall(text))
        elif amount is None:
            m = _BARE_AMOUNT.search(text)
            amount = float(m.group(1)) if m else None
        dividend = amount or 0.0
    if NO_SHARE_CHANGE in text:
        split, bonus, face_before = 1.0, 1.0, None
    return Terms(split, bonus, dividend, percent, face_before)
