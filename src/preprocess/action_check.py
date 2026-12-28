"""Compare splits, bonuses and demergers with what the share price really did.

NSE's old records contain wrong ex-dates, events that never happened and missing ones. A 1:10
split entered on the wrong day would show up as a 90% crash followed by a tenfold rise.
"""
from __future__ import annotations

import re
from datetime import date

import numpy as np

from ..scrapers.action_parse import NO_SHARE_CHANGE, parse_terms

SEARCH_ROWS = 15        # look this many trading days either side for a misdated event
SMALL = 0.25            # log size below which an event cannot be told from a normal move
JUMP = 0.25             # unexplained overnight log move worth reporting
_RESTRUCTURE = re.compile(r"demerg|scheme|arr?ang|amalg|spin|reduc|hive", re.I)
BIG_DIVIDEND = 0.05     # share of the price above which a dividend counts as an explanation
_DEMERGER = re.compile(r"demerg|spin", re.I)


def _day(d) -> int:
    return np.datetime64(d, "D").astype(np.int64)


def _date(n: int) -> date:
    return np.datetime64(int(n), "D").astype(date)


def check(events: list[dict], day: np.ndarray, open_: np.ndarray, close: np.ndarray) -> tuple[list[dict], list[dict]]:
    """Check one symbol's events against its raw prices, sorted by day.

    Returns (corrected events, overnight jumps that no event explains). Events are dicts with
    action_type, description and ex_date; dividends pass through untouched.
    """
    out = [dict(e) for e in events]
    if len(day) < 2:
        return out, []
    with np.errstate(all="ignore"):
        at_open = np.log(open_[1:] / close[:-1])
        at_close = np.log(close[1:] / close[:-1])
    # Row j (>= 1) holds the move into day j; the smaller of the two ignores a stray print.
    move = np.concatenate([[0.0], np.where(np.abs(at_open) < np.abs(at_close), at_open, at_close)])
    move[~np.isfinite(move)] = 0.0
    explained = np.zeros(len(day))
    used: set[int] = set()

    def miss(j: int, size: float) -> float:
        return min(abs(at_open[j - 1] - size), abs(at_close[j - 1] - size))

    # Entries reviewed by hand are taken as they are (config/missing_actions.csv).
    for e in out:
        i = int(np.searchsorted(day, _day(e["ex_date"])))
        if e.get("reviewed") and 0 < i < len(day):
            terms = parse_terms(e["description"], e["action_type"])
            explained[i] += np.log(terms.price_factor / terms.shares)
            used.add(i)

    # A bonus and a split often share an ex-date as two entries, so a day is judged as a whole
    # first, and entry by entry only if the total does not fit.
    by_day: dict[str, list[dict]] = {}
    for e in out:
        if not e.get("reviewed") and parse_terms(e["description"], e["action_type"]).shares != 1.0:
            by_day.setdefault(str(e["ex_date"]), []).append(e)

    def place(group: list[dict]) -> bool:
        """Find the day the price shows this change. False if it never does."""
        size = -float(sum(np.log(parse_terms(e["description"], e["action_type"]).shares) for e in group))
        i = int(np.searchsorted(day, _day(group[0]["ex_date"])))
        if i == 0 or i >= len(day) or size == 0.0:
            return True  # before the first price, or still to come
        tolerance = min(0.35, 0.5 * abs(size))
        near = [j for j in range(max(1, i - SEARCH_ROWS), min(len(day), i + SEARCH_ROWS + 1)) if j not in used]
        if i in near and miss(i, size) <= tolerance:
            j = i
        elif abs(size) < SMALL:
            explained[i] += size
            return True
        else:
            near = [j for j in near if miss(j, size) <= tolerance]
            if not near:
                return False
            j = min(near, key=lambda j: (miss(j, size), abs(j - i)))
        used.add(j)
        explained[j] += size
        if j != i:
            for e in group:
                e["description"] = f"{(e['description'] or '').strip()} (ex-date corrected from {e['ex_date']})"
                e["ex_date"] = _date(day[j])
        return True

    for _, group in sorted(by_day.items()):
        if place(group):
            continue
        for e in group:
            if len(group) > 1 and place([e]):
                continue
            # The price never moved, so the share change is ignored for adjustment.
            terms = parse_terms(e["description"], e["action_type"])
            if terms.dividend or terms.dividend_pct:
                e["description"] = f"{(e['description'] or '').strip()} {NO_SHARE_CHANGE}"
            else:
                e["action_type"] = "UNCONFIRMED"

    for e in out:
        i = int(np.searchsorted(day, _day(e["ex_date"])))
        terms = parse_terms(e["description"], e["action_type"])
        if 0 < i < len(day) and not e.get("reviewed"):
            if BIG_DIVIDEND < terms.dividend / close[i - 1] < 1:
                explained[i] += np.log(1.0 - terms.dividend / close[i - 1])
            explained[i] += np.log(terms.price_factor)

    left = move - explained
    for e in out:
        text = e["description"] or ""
        rights = e["action_type"] == "RIGHTS"
        if not rights and (e["action_type"] not in ("OTHER", "DEMERGER") or not _RESTRUCTURE.search(text)):
            continue
        if parse_terms(text, e["action_type"]).price_factor != 1.0:
            continue
        i = int(np.searchsorted(day, _day(e["ex_date"])))
        rows = [j for j in range(max(1, i - 1), min(len(day), i + 3)) if j not in used]
        floor = 0.04 if _DEMERGER.search(text) else 0.15
        if i == 0 or i >= len(day) or not rows:
            continue
        j = i if i in rows and abs(left[i]) > floor else max(rows, key=lambda j: abs(left[j]))
        # Demergers and rights can only take value out; a capital reduction can only raise the price.
        if (abs(left[j]) <= max(floor, 0.15 if j != i else 0)
                or ((rights or _DEMERGER.search(text)) and left[j] > 0)):
            continue
        # The first price after the event sets the split of value: the open, or the close if the
        # open was far from where trading settled.
        first = at_open[j - 1] if abs(at_open[j - 1] - at_close[j - 1]) < 0.08 else at_close[j - 1]
        factor = float(np.exp(first - explained[j]))
        if not rights:
            e["action_type"] = "DEMERGER"
        e["description"] = f"{re.sub(r' .price factor.*', '', text).strip()} (price factor {factor:.4f})"
        e["ex_date"] = _date(day[j])
        used.add(j)
        explained[j] += np.log(factor)
        left[j] = 0.0

    jumps = [{"ex_date": _date(day[j]), "ratio": float(np.exp(left[j])), "gap_days": int(day[j] - day[j - 1]),
              "before": float(close[j - 1]), "at_open": float(np.exp(at_open[j - 1] - explained[j])),
              "at_close": float(np.exp(at_close[j - 1] - explained[j])), "open": float(open_[j]), "close": float(close[j])}
             for j in np.flatnonzero(np.abs(left) > JUMP)]
    return out, jumps
