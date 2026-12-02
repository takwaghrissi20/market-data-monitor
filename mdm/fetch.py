"""Data sources. Every source returns the same shape:

    index:   DatetimeIndex named "date" (naive, normalized to midnight)
    columns: open, high, low, close, adj_close, volume
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

COLUMNS = ["open", "high", "low", "close", "adj_close", "volume"]


def empty_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=COLUMNS, index=pd.DatetimeIndex([], name="date"), dtype=float)


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Lower-case columns, strip timezones, keep only the standard columns."""
    if df.empty:
        return empty_frame()
    df = df.rename(columns=lambda c: str(c).strip().lower().replace(" ", "_"))
    if "adj_close" not in df.columns and "close" in df.columns:
        df["adj_close"] = df["close"]
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"source data is missing columns: {missing}")

    index = pd.DatetimeIndex(df.index)
    if index.tz is not None:
        index = index.tz_localize(None)  # keep the exchange-local calendar date
    df = df[COLUMNS].astype(float)
    df.index = index.normalize()
    df.index.name = "date"
    return df.sort_index()


def fetch_yahoo(ticker: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Daily bars from Yahoo Finance (free, no API key). `end` is inclusive."""
    import yfinance as yf

    raw = yf.Ticker(ticker).history(
        start=start.strftime("%Y-%m-%d"),
        end=(end + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
        interval="1d",
        auto_adjust=False,
        actions=False,
        raise_errors=True,
    )
    return normalize(raw)


def fetch_csv(ticker: str, csv_dir: Path, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Daily bars from `<csv_dir>/<ticker>.csv` (used by the demo and for offline testing)."""
    path = Path(csv_dir) / f"{ticker}.csv"
    if not path.exists():
        return empty_frame()
    df = normalize(pd.read_csv(path, index_col="date", parse_dates=["date"]))
    return df[(df.index >= start.normalize()) & (df.index <= end.normalize())]
