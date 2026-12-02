"""Generate synthetic prices with known, deliberately injected data problems.

Lets you show the monitor working without internet access and proves every
check fires on the problem it was built for.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .calendars import expected_sessions
from .fetch import COLUMNS

EXCHANGE = "NYSE"

# ticker -> the problem injected into it
SCENARIOS = {
    "DEMO_OK": "clean data, should produce no issue",
    "DEMO_GAP": "two sessions missing",
    "DEMO_STALE": "feed stopped two sessions ago",
    "DEMO_SPIKE": "one bad tick (+35%) that reverts the next day",
    "DEMO_FLAT": "frozen price for the last 4 sessions with zero volume",
    "DEMO_BADBAR": "high below low on the last bar, empty close before",
}


def _random_walk(rng: np.random.Generator, sessions: pd.DatetimeIndex, s0: float) -> pd.DataFrame:
    n = len(sessions)
    close = s0 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, n)))
    open_ = np.concatenate([[s0], close[:-1]]) * np.exp(rng.normal(0, 0.003, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, n)))
    volume = rng.integers(1_000_000, 5_000_000, n).astype(float)
    df = pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "adj_close": close, "volume": volume},
        index=pd.DatetimeIndex(sessions, name="date"),
    )
    return df[COLUMNS].round(4)


def generate(csv_dir: Path, as_of: pd.Timestamp, lookback_days: int, seed: int = 7) -> list[str]:
    rng = np.random.default_rng(seed)
    sessions = expected_sessions(EXCHANGE, as_of - pd.Timedelta(days=lookback_days), as_of)
    csv_dir.mkdir(parents=True, exist_ok=True)

    for i, ticker in enumerate(SCENARIOS):
        df = _random_walk(rng, sessions, s0=50 + 25 * i)

        if ticker == "DEMO_GAP":
            df = df.drop(sessions[[-3, -4]])
        elif ticker == "DEMO_STALE":
            df = df.iloc[:-2]
        elif ticker == "DEMO_SPIKE":
            df.loc[sessions[-2], ["open", "high", "low", "close", "adj_close"]] *= 1.35
        elif ticker == "DEMO_FLAT":
            frozen = df.loc[sessions[-5], "close"]
            df.loc[sessions[-4:], ["open", "high", "low", "close", "adj_close"]] = frozen
            df.loc[sessions[-4:], "volume"] = 0
        elif ticker == "DEMO_BADBAR":
            last = sessions[-1]
            df.loc[last, "high"] = df.loc[last, "low"] * 0.98
            df.loc[sessions[-3], ["close", "adj_close"]] = np.nan

        df.to_csv(csv_dir / f"{ticker}.csv")

    return list(SCENARIOS)
