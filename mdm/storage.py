"""SQLite storage: price history, one row per run, and every issue found."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .checks import Issue

SCHEMA = """
CREATE TABLE IF NOT EXISTS prices (
    ticker     TEXT NOT NULL,
    date       TEXT NOT NULL,
    open       REAL, high REAL, low REAL, close REAL, adj_close REAL, volume REAL,
    source     TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (ticker, date)
);
CREATE TABLE IF NOT EXISTS runs (
    run_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at   TEXT NOT NULL,
    as_of        TEXT NOT NULL,
    source       TEXT NOT NULL,
    n_tickers    INTEGER NOT NULL,
    n_issues     INTEGER NOT NULL,
    max_severity TEXT NOT NULL,
    duration_s   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS issues (
    run_id     INTEGER NOT NULL REFERENCES runs(run_id),
    ticker     TEXT NOT NULL,
    check_name TEXT NOT NULL,
    severity   TEXT NOT NULL,
    date       TEXT,
    message    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_issues_ticker ON issues(ticker, date);
"""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)

    def upsert_prices(self, ticker: str, df: pd.DataFrame, source: str) -> int:
        if df.empty:
            return 0
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        clean = df.astype(object).where(df.notna(), None)
        rows = [
            (ticker, d.strftime("%Y-%m-%d"), r.open, r.high, r.low, r.close, r.adj_close, r.volume, source, now)
            for d, r in clean.iterrows()
        ]
        with self.conn:
            self.conn.executemany(
                """
                INSERT INTO prices (ticker, date, open, high, low, close, adj_close, volume, source, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (ticker, date) DO UPDATE SET
                    open = excluded.open, high = excluded.high, low = excluded.low,
                    close = excluded.close, adj_close = excluded.adj_close,
                    volume = excluded.volume, source = excluded.source, fetched_at = excluded.fetched_at
                """,
                rows,
            )
        return len(rows)

    def record_run(self, *, started_at, as_of, source, n_tickers, issues: list[Issue], max_severity, duration_s) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO runs (started_at, as_of, source, n_tickers, n_issues, max_severity, duration_s)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (started_at, as_of, source, n_tickers, len(issues), max_severity, round(duration_s, 2)),
            )
            run_id = cur.lastrowid
            self.conn.executemany(
                "INSERT INTO issues (run_id, ticker, check_name, severity, date, message) VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (run_id, i.ticker, i.check, i.severity.name, i.to_dict()["date"], i.message)
                    for i in issues
                ],
            )
        return run_id

    def close(self) -> None:
        self.conn.close()
