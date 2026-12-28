"""Shared engine for the price-history features.

History is held as flat numpy arrays sorted by (name, date), and indicators run on
blocks of [row position x name] matrices. Only rows that differ from what is already
stored are written, so a daily run writes roughly one day of data, while a new split
rewrites just that symbol's history. The comparison needs no saved state: an
interrupted run is repaired by the next one.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Iterator, Optional

import numpy as np
import pandas as pd

from ..storage.database import get_engine
from . import _indicators as I

_FETCH_ROWS = 100_000
_WRITE_ROWS = 50_000   # rows per commit, so other processes are not locked out for long
_BLOCK_NAMES = 256     # names per matrix block
_WORKERS = 4
_KEY_DAYS = 100_000    # larger than any day number since 1970


@dataclass
class Panel:
    """Rows sorted by (name, date). `code` indexes `names`; `day` is days since 1970."""
    names: np.ndarray
    code: np.ndarray
    day: np.ndarray
    values: dict[str, np.ndarray]

    def __len__(self) -> int:
        return len(self.code)

    @property
    def bounds(self) -> np.ndarray:
        """Start offset of each name, plus the end."""
        return np.searchsorted(self.code, np.arange(len(self.names) + 1))


@contextmanager
def _raw_connection() -> Iterator:
    con = get_engine().raw_connection()
    try:
        yield con
    finally:
        con.close()


def load(table: str, name_col: str, columns: list[str],
         names: Optional[list[str]] = None, since: Optional[str] = None) -> Panel:
    """Read `columns` in a single table scan (the keys lead with date, so there is
    no cheap way to seek by name, but reading from a date on is cheap)."""
    sql = f"SELECT {name_col}, date, {', '.join(columns)} FROM {table}"
    params: list[str] = []
    where = []
    if since:
        where.append("date >= ?")
        params.append(since)
    if names is not None:
        where.append(f"+{name_col} IN ({', '.join('?' * len(names))})")
        params += names
    if where:
        sql += " WHERE " + " AND ".join(where)

    name_ids: dict[str, int] = {}
    day_ids: dict[str, int] = {}
    codes, days = [], []
    cols: list[list[np.ndarray]] = [[] for _ in columns]
    with _raw_connection() as con:
        cur = con.cursor()
        cur.execute(sql, params)
        while rows := cur.fetchmany(_FETCH_ROWS):
            name, day, *vals = zip(*rows)
            codes.append(np.fromiter((name_ids.setdefault(n, len(name_ids)) for n in name), np.int64, len(rows)))
            days.append(np.fromiter((day_ids.setdefault(d, len(day_ids)) for d in day), np.int64, len(rows)))
            for out, v in zip(cols, vals):
                out.append(np.array(v, dtype=float))  # NULL -> NaN
        cur.close()
    if not codes:
        return Panel(np.array([], dtype=object), np.array([], np.int64), np.array([], np.int64),
                     {c: np.array([], float) for c in columns})

    all_names = np.array(list(name_ids), dtype=object)
    order = np.argsort(all_names)
    rank = np.empty(len(order), np.int64)
    rank[order] = np.arange(len(order))
    code = rank[np.concatenate(codes)]
    day_no = np.array(list(day_ids), dtype="datetime64[D]").astype(np.int64)
    day = day_no[np.concatenate(days)]
    idx = np.argsort(code * _KEY_DAYS + day)
    return Panel(all_names[order], code[idx], day[idx],
                 {c: np.concatenate(cols[i])[idx] for i, c in enumerate(columns)})


def changed_rows(panel: Panel, new: dict[str, np.ndarray], stored: Panel) -> np.ndarray:
    """Row numbers of `panel` that are missing from `stored`, or differ from it."""
    if not len(stored):
        return np.arange(len(panel))
    to_code = np.searchsorted(panel.names, stored.names)
    known = to_code < len(panel.names)
    known[known] = panel.names[to_code[known]] == stored.names[known]
    keep = known[stored.code]
    stored_key = to_code[stored.code[keep]] * _KEY_DAYS + stored.day[keep]
    key = panel.code * _KEY_DAYS + panel.day
    pos = np.searchsorted(stored_key, key)
    found = pos < len(stored_key)
    found[found] = stored_key[pos[found]] == key[found]
    differs = ~found
    for col, values in new.items():
        old = stored.values[col][keep][pos[found]]
        differs[found] |= ~np.isclose(values[found], old, rtol=1e-9, atol=1e-12, equal_nan=True)
    return np.flatnonzero(differs)


def write(table: str, name_col: str, panel: Panel, rows: np.ndarray,
          values: dict[str, np.ndarray]) -> int:
    """Upsert the given panel rows. `values` arrays are aligned with `rows`."""
    if not len(rows):
        return 0
    order = np.lexsort((panel.code[rows], panel.day[rows]))  # primary-key order
    cols = list(values)
    sql = (f"INSERT INTO {table} (date, {name_col}, {', '.join(cols)}, created_at) "
           f"VALUES ({', '.join('?' * (len(cols) + 3))}) "
           f"ON CONFLICT (date, {name_col}) DO UPDATE SET "
           + ", ".join(f"{c}=excluded.{c}" for c in cols))
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S.%f")
    with _raw_connection() as con:
        cur = con.cursor()
        try:
            for i in range(0, len(order), _WRITE_ROWS):
                part = order[i:i + _WRITE_ROWS]
                src = rows[part]
                cur.executemany(sql, zip(
                    panel.day[src].astype("datetime64[D]").astype(str).tolist(),
                    panel.names[panel.code[src]].tolist(),
                    *(values[c][part].tolist() for c in cols),  # sqlite3 stores NaN as NULL
                    [now] * len(part),
                ))
                con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            cur.close()
    return len(rows)


def _year_first(panel: Panel) -> np.ndarray:
    """First close of the same calendar year, per row."""
    year = panel.day.astype("datetime64[D]").astype("datetime64[Y]").astype(np.int64)
    starts = np.ones(len(panel), bool)
    starts[1:] = (panel.code[1:] != panel.code[:-1]) | (year[1:] != year[:-1])
    first = np.maximum.accumulate(np.where(starts, np.arange(len(panel)), 0))
    return panel.values["close"][first]


def _indicators(close: pd.DataFrame, high: pd.DataFrame, low: pd.DataFrame,
                bench: Optional[pd.DataFrame]) -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    for name, n in (("1d", 1), ("1w", 5), ("1m", 21), ("3m", 63), ("6m", 126), ("1y", 252)):
        out[f"ret_{name}"] = close / close.shift(n) - 1.0

    out["sma_20"] = I.sma(close, 20)
    out["sma_50"] = I.sma(close, 50)
    out["sma_200"] = I.sma(close, 200)
    out["ema_12"] = I.ema(close, 12)
    out["ema_26"] = I.ema(close, 26)
    out["rsi_14"] = I.rsi(close, 14)

    out["macd"] = out["ema_12"] - out["ema_26"]
    out["macd_signal"] = out["macd"].ewm(span=9, adjust=False, min_periods=9).mean()
    out["macd_hist"] = out["macd"] - out["macd_signal"]

    band = 2.0 * close.rolling(20, min_periods=20).std(ddof=0)
    out["bb_mid"] = out["sma_20"]
    out["bb_upper"] = out["sma_20"] + band
    out["bb_lower"] = out["sma_20"] - band

    out["atr_14"] = I.atr(high, low, close, 14)
    out["rvol_20"] = I.realized_vol(close, 20)
    out["rvol_60"] = I.realized_vol(close, 60)

    out["high_52w"] = high.rolling(252, min_periods=20).max()
    out["low_52w"] = low.rolling(252, min_periods=20).min()
    out["dist_high_52w_pct"] = (close / out["high_52w"] - 1.0) * 100.0
    out["dist_low_52w_pct"] = (close / out["low_52w"] - 1.0) * 100.0
    out["drawdown_pct"] = I.rolling_drawdown_pct(close)
    if bench is not None:
        out["beta_60d"] = I.rolling_beta(out["ret_1d"], bench / bench.shift(1) - 1.0, 60)
    return out


def features(panel: Panel, bench: Optional[pd.Series] = None) -> dict[str, np.ndarray]:
    """All indicators for a panel with close/high/low, aligned with its rows.

    `bench` is a close series indexed by day number. Windows count each name's own
    rows, so names are packed by row position and never aligned by calendar date.
    """
    close = panel.values["close"]
    series = {"close": close, "high": panel.values["high"], "low": panel.values["low"]}
    if bench is not None:
        # A name's days without a benchmark value carry its previous one forward.
        series["bench"] = (pd.Series(bench.reindex(panel.day).to_numpy())
                           .groupby(panel.code).ffill().to_numpy())
    bounds = panel.bounds
    with np.errstate(all="ignore"):
        result = {"ret_ytd": close / _year_first(panel) - 1.0}

    # Similar lengths share a block, so short histories do not pad out long ones.
    by_length = np.argsort(np.diff(bounds), kind="stable")
    blocks = [by_length[i:i + _BLOCK_NAMES] for i in range(0, len(by_length), _BLOCK_NAMES)]

    def run(names: np.ndarray) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        length = bounds[names + 1] - bounds[names]
        mask = np.arange(length.max())[None, :] < length[:, None]
        rows = np.concatenate([np.arange(bounds[n], bounds[n + 1]) for n in names])
        wide = {}
        for key, flat in series.items():
            m = np.full(mask.shape, np.nan)
            m[mask] = flat[rows]
            wide[key] = pd.DataFrame(m.T)
        with np.errstate(all="ignore"):  # zero prices divide by zero; inf becomes NULL below
            out = _indicators(wide["close"], wide["high"], wide["low"], wide.get("bench"))
        return rows, {k: v.to_numpy().T[mask] for k, v in out.items()}

    with ThreadPoolExecutor(_WORKERS) as pool:
        for rows, out in pool.map(run, blocks):
            for key, flat in out.items():
                result.setdefault(key, np.empty(len(panel)))[rows] = flat
    for flat in result.values():
        flat[np.isinf(flat)] = np.nan
    return result


def _carry_peak(panel: Panel, values: dict[str, np.ndarray], stored: Panel) -> None:
    """Measure drawdown_pct from the all-time peak when the panel starts mid-history."""
    if not len(stored):
        return
    first = panel.bounds[:-1]
    # Each name's first stored row, if it is the same day as its first panel row.
    at = np.minimum(np.searchsorted(stored.names, panel.names), len(stored.names) - 1)
    row = stored.bounds[at]
    same = (stored.names[at] == panel.names) & (stored.day[row] == panel.day[first])
    before = np.where(same, stored.values["drawdown_pct"][row], np.nan)
    close = panel.values["close"]
    with np.errstate(all="ignore"):
        peak = close[first] / (1.0 + np.nan_to_num(before) / 100.0)
        from_peak = (close / peak[panel.code] - 1.0) * 100.0
    values["drawdown_pct"] = np.fmin(values["drawdown_pct"], from_peak)


def update_features(table: str, name_col: str, panel: Panel, signature: list[str],
                    bench: Optional[pd.Series] = None,
                    names: Optional[list[str]] = None, exclude: tuple[str, ...] = (),
                    since: Optional[str] = None, write_from: Optional[str] = None) -> int:
    """Compute features for `panel` and store the rows that changed.

    `since` means the panel starts mid-history: rows before `write_from` only warm up the
    indicators, and the drawdown takes the earlier peak from what is stored.

    `signature` lists stored columns that together react to any change in the inputs,
    which avoids reading the whole feature table back.
    """
    values = {c: v for c, v in features(panel, bench).items() if c not in exclude}
    stored = load(table, name_col, signature + (["drawdown_pct"] if since else []), names, since)
    if since:
        _carry_peak(panel, values, stored)
    enough = np.diff(panel.bounds)[panel.code] >= 2  # single-row names have no features
    rows = changed_rows(panel, {c: values[c] for c in signature}, stored)
    rows = rows[enough[rows]]
    if write_from:
        rows = rows[panel.day[rows] >= np.datetime64(write_from, "D").astype(np.int64)]
    return write(table, name_col, panel, rows, {c: v[rows] for c, v in values.items()})
