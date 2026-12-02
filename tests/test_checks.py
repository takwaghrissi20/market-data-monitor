import numpy as np
import pandas as pd
import pytest

from mdm.checks import Severity, run_checks
from mdm.config import CheckSettings

SETTINGS = CheckSettings()
SESSIONS = pd.bdate_range("2026-06-01", periods=60, name="date")


def make_prices(sessions=SESSIONS, seed=0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(sessions))))
    df = pd.DataFrame(
        {
            "open": close * 0.999,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "adj_close": close,
            "volume": 1_000_000.0,
        },
        index=pd.DatetimeIndex(sessions, name="date"),
    )
    return df


def checks_found(df, sessions=SESSIONS, check_volume=True):
    return {i.check for i in run_checks("TEST", df, sessions, SETTINGS, check_volume)}


def test_clean_data_has_no_issue():
    assert run_checks("TEST", make_prices(), SESSIONS, SETTINGS) == []


def test_empty_data_is_critical():
    issues = run_checks("TEST", make_prices().iloc[0:0], SESSIONS, SETTINGS)
    assert [(i.check, i.severity) for i in issues] == [("no_data", Severity.CRITICAL)]


def test_stale_data():
    issues = run_checks("TEST", make_prices().iloc[:-2], SESSIONS, SETTINGS)
    stale = [i for i in issues if i.check == "stale_data"]
    assert len(stale) == 1
    assert stale[0].severity == Severity.CRITICAL
    assert "2 session(s) behind" in stale[0].message


def test_missing_session_in_the_middle():
    df = make_prices().drop(SESSIONS[30])
    issues = [i for i in run_checks("TEST", df, SESSIONS, SETTINGS) if i.check == "missing_session"]
    assert [i.date for i in issues] == [SESSIONS[30]]
    assert issues[0].severity == Severity.WARNING


def test_many_missing_sessions_become_critical():
    df = make_prices().drop(SESSIONS[10:20])
    issues = [i for i in run_checks("TEST", df, SESSIONS, SETTINGS) if i.check == "missing_session"]
    assert len(issues) == 10
    assert all(i.severity == Severity.CRITICAL for i in issues)


def test_bar_on_a_holiday():
    df = make_prices()
    holiday = SESSIONS[20]
    assert "unexpected_date" in checks_found(df, SESSIONS.drop(holiday))


def test_duplicate_dates():
    df = make_prices()
    df = pd.concat([df, df.iloc[[5]]]).sort_index()
    assert "duplicate_date" in checks_found(df)


def test_missing_value():
    df = make_prices()
    df.loc[SESSIONS[40], "close"] = np.nan
    assert "missing_value" in checks_found(df)


@pytest.mark.parametrize(
    "column, factor",
    [("high", 0.5), ("low", 1.5), ("close", -1.0)],
)
def test_ohlc_inconsistent(column, factor):
    df = make_prices()
    df.loc[SESSIONS[40], column] *= factor
    assert "ohlc_inconsistent" in checks_found(df)


def test_flat_prices():
    df = make_prices()
    df.loc[SESSIONS[-3:], ["open", "high", "low", "close", "adj_close"]] = df.loc[SESSIONS[-4], "close"]
    flat = [i for i in run_checks("TEST", df, SESSIONS, SETTINGS) if i.check == "flat_price"]
    assert [i.date for i in flat] == [SESSIONS[-2], SESSIONS[-1]]  # 3 and 4 identical closes


def test_bad_tick_is_an_outlier():
    df = make_prices()
    df.loc[SESSIONS[45], ["open", "high", "low", "close", "adj_close"]] *= 1.30
    outliers = [i.date for i in run_checks("TEST", df, SESSIONS, SETTINGS) if i.check == "return_outlier"]
    assert SESSIONS[45] in outliers  # the spike
    assert SESSIONS[46] in outliers  # and the drop back


def test_zero_volume_only_when_enabled():
    df = make_prices()
    df.loc[SESSIONS[50], "volume"] = 0
    assert "low_volume" in checks_found(df, check_volume=True)
    assert "low_volume" not in checks_found(df, check_volume=False)
