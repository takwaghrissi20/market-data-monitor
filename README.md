# Market Data Monitor

![CI](https://github.com/takwaghrissi20/market-data-monitor/actions/workflows/ci.yml/badge.svg)

A daily **data-quality monitor for end-of-day stock prices**. Before the market opens it
downloads the latest daily bars, checks that the data is complete, fresh and plausible,
stores everything in SQLite and alerts (Telegram / Slack / email) when something is wrong.
It runs unattended on Linux with **cron**.

Trading systems are only as good as their input data: a frozen feed, a missing session or
one bad tick can silently corrupt signals and positions. This project automates the
pre-market check that a data or dev team does every morning.

## What it checks

| Check | Catches | Severity |
|---|---|---|
| `stale_data` | latest bar is older than the last finished session (feed stopped) | CRITICAL |
| `missing_session` | trading days with no bar, using the **real exchange calendar** (holidays, early closes) | WARNING, CRITICAL if > 5 |
| `unexpected_date` | bars on weekends or holidays (timezone / calendar bugs upstream) | WARNING |
| `duplicate_date` | two bars for the same day | WARNING |
| `missing_value` | empty open / high / low / close / volume | CRITICAL |
| `ohlc_inconsistent` | `high < max(open, close)`, `low > min(open, close)`, prices ≤ 0 | CRITICAL |
| `flat_price` | the same close N sessions in a row (frozen feed) | WARNING |
| `return_outlier` | daily return with a robust z-score > 6, or a move > 15% | WARNING |
| `low_volume` | zero volume (can be disabled, e.g. for FX or indices) | WARNING |

**Outlier detection** uses a *robust* z-score: the median and the MAD (median absolute
deviation) of the **previous** 20 returns, instead of the mean and standard deviation. A
single bad tick therefore cannot inflate the volatility estimate and hide itself, and the
check adapts to each stock's own volatility (a 4% move is normal for some stocks and
extreme for an index ETF).

**Daily mode vs audit mode:** by default only issues from the last 5 sessions are reported,
so the same old event is not re-alerted every morning. `--full` audits the whole history.

## Architecture

```
cron (Mon-Fri) ──> scripts/run_daily.sh   (.env secrets, flock lock, daily logs, log rotation)
                      │
                      └─> python -m mdm run
                            1. calendars.py  expected sessions per exchange (pandas_market_calendars)
                            2. fetch.py      Yahoo Finance or CSV -> one normalized OHLCV format
                            3. storage.py    upsert into SQLite (prices, runs, issues)
                            4. checks.py     9 independent data-quality checks
                            5. alerts.py     text report -> Telegram / Slack / email
                            6. exit code     0 OK · 1 WARNING · 2 CRITICAL
```

The exit code lets cron, a scheduler or CI react without parsing any output.

## Quick start

```bash
git clone https://github.com/takwaghrissi20/market-data-monitor.git
cd market-data-monitor
./scripts/setup.sh                 # venv + dependencies + tests + demo

.venv/bin/python -m mdm demo --no-alerts     # synthetic data with injected problems, no internet needed
.venv/bin/python -m mdm run --no-alerts      # real prices from Yahoo Finance
.venv/bin/python -m mdm run --full --no-alerts   # audit the whole lookback window
```

Demo output (each injected problem is caught; the clean ticker raises nothing):

```
[CRITICAL] Market data check as of 2026-12-02 14:53 UTC: 6 tickers, 14 issue(s)
CRITICAL DEMO_BADBAR  missing_value      2026-11-27: empty close
CRITICAL DEMO_BADBAR  ohlc_inconsistent  2026-12-01: high below open/close (O=192.2 H=186.6 L=190.4 C=190.7)
CRITICAL DEMO_STALE   stale_data         last bar is 2026-11-27 but expected 2026-12-01 (2 session(s) behind)
WARNING  DEMO_FLAT    flat_price         2026-12-01: close 174.9 unchanged for 5 sessions
WARNING  DEMO_GAP     missing_session    2026-11-25: no bar for a trading session
WARNING  DEMO_SPIKE   return_outlier     2026-11-30: daily return +36.0% (robust z=+28.1)
WARNING  DEMO_SPIKE   return_outlier     2026-12-01: daily return -24.3% (robust z=-25.3)
...
```

## Configuration

`config.toml` holds the tickers (grouped by exchange so the right holiday calendar is used)
and every threshold. Alert channels are read from `.env` (copy `.env.example`), which is
git-ignored.

## Scheduling with cron

```bash
./scripts/install_cron.sh          # Mon-Fri 07:30 (before Paris open) and 14:00 (before NYSE open)
crontab -l                         # verify
tail -f logs/run_$(date -u +%Y%m%d).log
```

`run_daily.sh` takes a `flock` lock so two runs never overlap, writes one log per day and
deletes logs older than 30 days.

## Querying the history

```bash
sqlite3 data/prices.db "SELECT run_id, as_of, n_issues, max_severity FROM runs ORDER BY run_id DESC LIMIT 10;"
sqlite3 data/prices.db "SELECT ticker, check_name, COUNT(*) FROM issues GROUP BY 1, 2 ORDER BY 3 DESC;"
```

## Tests

```bash
.venv/bin/python -m pytest -v
```

Unit tests cover each check on synthetic data; an end-to-end test runs the full pipeline
(CSV -> SQLite -> JSON report -> exit code). GitHub Actions runs them on every push.

## Possible extensions

- Cross-source validation (compare two vendors and flag disagreements)
- Corporate-action awareness (splits / dividends explain some large moves)
- A Grafana dashboard on top of the `runs` and `issues` tables
- An intraday mode for live data
