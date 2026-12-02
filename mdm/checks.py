"""Data-quality checks for one ticker's daily bars.

Each check has the same signature:

    check(ticker, df, sessions, settings, check_volume) -> list[Issue]

where `df` is the normalized price frame (see fetch.py) and `sessions` is the
exchange calendar's list of sessions that should have a bar.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

import numpy as np
import pandas as pd

from .config import CheckSettings

PRICE_COLS = ["open", "high", "low", "close"]


class Severity(IntEnum):
    INFO = 10
    WARNING = 20
    CRITICAL = 30


@dataclass
class Issue:
    ticker: str
    check: str
    severity: Severity
    message: str
    date: pd.Timestamp | None = None

    def to_dict(self) -> dict:
        return {
            "ticker": self.ticker,
            "check": self.check,
            "severity": self.severity.name,
            "date": None if self.date is None else self.date.strftime("%Y-%m-%d"),
            "message": self.message,
        }


def _d(ts: pd.Timestamp) -> str:
    return ts.strftime("%Y-%m-%d")


# --------------------------------------------------------------------------- checks


def check_duplicate_dates(ticker, df, sessions, s, check_volume):
    dups = df.index[df.index.duplicated()].unique()
    return [
        Issue(ticker, "duplicate_date", Severity.WARNING, f"{_d(d)}: more than one bar for this date", d)
        for d in dups
    ]


def check_staleness(ticker, df, sessions, s, check_volume):
    """The latest bar must be the latest finished session."""
    if len(sessions) == 0:
        return []
    last_expected, last_bar = sessions[-1], df.index.max()
    if last_bar >= last_expected:
        return []
    behind = int((sessions > last_bar).sum())
    return [
        Issue(
            ticker,
            "stale_data",
            Severity.CRITICAL,
            f"last bar is {_d(last_bar)} but expected {_d(last_expected)} ({behind} session(s) behind)",
            last_expected,
        )
    ]


def check_missing_sessions(ticker, df, sessions, s, check_volume):
    """Gaps: sessions between the first and last bar that have no data."""
    inner = sessions[(sessions >= df.index.min()) & (sessions <= df.index.max())]
    missing = inner.difference(df.index)
    severity = Severity.CRITICAL if len(missing) > s.missing_sessions_critical else Severity.WARNING
    return [
        Issue(ticker, "missing_session", severity, f"{_d(d)}: no bar for a trading session", d)
        for d in missing
    ]


def check_unexpected_dates(ticker, df, sessions, s, check_volume):
    """Bars on weekends/holidays usually mean a timezone or calendar bug upstream."""
    if len(sessions) == 0:
        return []
    window = df.index[(df.index >= sessions[0]) & (df.index <= sessions[-1])]
    extra = window.difference(sessions)
    return [
        Issue(ticker, "unexpected_date", Severity.WARNING, f"{_d(d)}: bar on a non-trading day", d)
        for d in extra
    ]


def check_missing_values(ticker, df, sessions, s, check_volume):
    cols = PRICE_COLS + (["volume"] if check_volume else [])
    nan_rows = df[cols].isna()
    issues = []
    for d, row in nan_rows[nan_rows.any(axis=1)].iterrows():
        empty = [c for c in cols if row[c]]
        issues.append(Issue(ticker, "missing_value", Severity.CRITICAL, f"{_d(d)}: empty {', '.join(empty)}", d))
    return issues


def check_ohlc_consistency(ticker, df, sessions, s, check_volume):
    """low <= open, close <= high and every price > 0."""
    d = df.dropna(subset=PRICE_COLS)
    tol = 1e-4 * d["close"].abs()  # vendors round prices; ignore tiny differences
    body_high = d[["open", "close"]].max(axis=1)
    body_low = d[["open", "close"]].min(axis=1)
    problems = {
        "high below open/close": d["high"] < body_high - tol,
        "low above open/close": d["low"] > body_low + tol,
        "non-positive price": (d[PRICE_COLS] <= 0).any(axis=1),
    }
    issues = []
    for date in d.index[np.logical_or.reduce(list(problems.values()))]:
        reasons = [name for name, mask in problems.items() if mask.loc[date].any()]
        row = d.loc[date]
        issues.append(
            Issue(
                ticker,
                "ohlc_inconsistent",
                Severity.CRITICAL,
                f"{_d(date)}: {', '.join(reasons)} "
                f"(O={row['open']:.4g} H={row['high']:.4g} L={row['low']:.4g} C={row['close']:.4g})",
                date,
            )
        )
    return issues


def check_flat_prices(ticker, df, sessions, s, check_volume):
    """The same close N sessions in a row is a classic symptom of a frozen feed."""
    close = df["close"].dropna()
    unchanged = close.diff().eq(0)
    run = unchanged.groupby((~unchanged).cumsum()).cumsum()  # consecutive unchanged days
    flat = run[run + 1 >= s.flat_price_sessions]
    return [
        Issue(
            ticker,
            "flat_price",
            Severity.WARNING,
            f"{_d(d)}: close {close.loc[d]:.4g} unchanged for {int(n) + 1} sessions",
            d,
        )
        for d, n in flat.items()
    ]


def check_return_outliers(ticker, df, sessions, s, check_volume):
    """Flag daily returns that are extreme compared with the ticker's own recent volatility.

    Uses a robust z-score (median and MAD instead of mean and std) computed on the
    previous `rolling_window` returns only, so one bad tick cannot hide itself by
    inflating the volatility estimate.
    """
    price = df["adj_close"].where(df["adj_close"] > 0).dropna()
    price = price[~price.index.duplicated(keep="last")]
    log_ret = np.log(price).diff().dropna()
    if log_ret.empty:
        return []

    w = s.rolling_window
    median = log_ret.rolling(w, min_periods=w // 2).median().shift(1)
    mad = (
        log_ret.rolling(w, min_periods=w // 2)
        .apply(lambda x: np.median(np.abs(x - np.median(x))), raw=True)
        .shift(1)
    )
    sigma = (1.4826 * mad).replace(0, np.nan)
    z = (log_ret - median) / sigma
    simple_ret = np.expm1(log_ret)

    is_outlier = (z.abs() > s.robust_z_threshold) | (simple_ret.abs() > s.abs_return_threshold)
    issues = []
    for d in log_ret.index[is_outlier.fillna(False)]:
        z_txt = "n/a" if pd.isna(z.loc[d]) else f"{z.loc[d]:+.1f}"
        issues.append(
            Issue(
                ticker,
                "return_outlier",
                Severity.WARNING,
                f"{_d(d)}: daily return {simple_ret.loc[d]:+.1%} (robust z={z_txt})",
                d,
            )
        )
    return issues


def check_volume(ticker, df, sessions, s, check_volume):
    if not check_volume:
        return []
    vol = df["volume"].dropna()
    low = vol[vol < s.min_volume]
    return [
        Issue(ticker, "low_volume", Severity.WARNING, f"{_d(d)}: volume {v:,.0f}", d) for d, v in low.items()
    ]


ALL_CHECKS = [
    check_staleness,
    check_missing_sessions,
    check_unexpected_dates,
    check_duplicate_dates,
    check_missing_values,
    check_ohlc_consistency,
    check_flat_prices,
    check_return_outliers,
    check_volume,
]


def run_checks(
    ticker: str,
    df: pd.DataFrame,
    sessions: pd.DatetimeIndex,
    settings: CheckSettings,
    check_volume: bool = True,
) -> list[Issue]:
    if df.empty:
        return [Issue(ticker, "no_data", Severity.CRITICAL, "the source returned no data")]
    issues: list[Issue] = []
    for check in ALL_CHECKS:
        issues.extend(check(ticker, df, sessions, settings, check_volume))
    return issues
