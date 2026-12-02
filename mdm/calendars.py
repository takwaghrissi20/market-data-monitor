"""Exchange trading calendars: which sessions *should* have a daily bar."""
from __future__ import annotations

import logging

import pandas as pd

log = logging.getLogger(__name__)


def expected_sessions(exchange: str, start: pd.Timestamp, as_of: pd.Timestamp) -> pd.DatetimeIndex:
    """Trading sessions between `start` and `as_of` whose market close has already happened.

    `as_of` must be timezone-aware (UTC). A session that is still open (or has not
    started yet) is not expected to have a final daily bar, so it is excluded.
    Holidays and early closes come from pandas_market_calendars.
    """
    try:
        import pandas_market_calendars as mcal
    except ImportError:  # pragma: no cover - fallback when the package is missing
        log.warning("pandas_market_calendars not installed: using Mon-Fri, holidays ignored")
        days = pd.bdate_range(start.normalize().tz_localize(None), as_of.normalize().tz_localize(None))
        if as_of.hour < 22:  # assume today's session is not finished yet
            days = days[days < as_of.normalize().tz_localize(None)]
        return pd.DatetimeIndex(days, name="date")

    calendar = mcal.get_calendar(exchange)
    schedule = calendar.schedule(start_date=start.date(), end_date=as_of.date())
    schedule = schedule[schedule["market_close"] <= as_of]
    return pd.DatetimeIndex(schedule.index, name="date").normalize()
