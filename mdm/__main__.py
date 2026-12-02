"""Command line entry point.

    python -m mdm run   [--config config.toml] [--as-of YYYY-MM-DD] [--full] [--no-alerts]
    python -m mdm demo  [--no-alerts]
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

from . import demo, runner
from .config import Universe, load_config


def _parse_as_of(value: str | None) -> pd.Timestamp:
    if value is None:
        return pd.Timestamp.now(tz="UTC").floor("min")
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        # A bare date means "end of that day": every session of that day has closed.
        ts = (ts.normalize() + pd.Timedelta(hours=23, minutes=59)).tz_localize("UTC")
    return ts.tz_convert("UTC")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mdm", description="Daily market data quality monitor")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="fetch prices, run the checks, alert")
    p_run.add_argument("--config", default="config.toml")
    p_run.add_argument("--source", choices=["yahoo", "csv"], default="yahoo")
    p_run.add_argument("--csv-dir", type=Path, default=Path("sample_data"))
    p_run.add_argument("--as-of", help="evaluate as of this date/time (default: now, UTC)")
    p_run.add_argument("--full", action="store_true", help="report issues over the whole lookback, not only recent ones")
    p_run.add_argument("--no-alerts", action="store_true", help="print the report but do not send alerts")

    p_demo = sub.add_parser("demo", help="run on synthetic data with injected problems (no internet needed)")
    p_demo.add_argument("--config", default="config.toml")
    p_demo.add_argument("--no-alerts", action="store_true")

    for p in (p_run, p_demo):
        p.add_argument("-v", "--verbose", action="store_true")

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    cfg = load_config(args.config)

    if args.command == "demo":
        as_of = _parse_as_of(None)
        csv_dir = Path(args.config).resolve().parent / "sample_data"
        tickers = demo.generate(csv_dir, as_of, cfg.checks.lookback_days)
        cfg.universes = [Universe(exchange=demo.EXCHANGE, tickers=tickers)]
        cfg.db_path = cfg.db_path.with_name("demo.db")
        print("Injected problems:")
        for ticker, problem in demo.SCENARIOS.items():
            print(f"  {ticker:<12} {problem}")
        print()
        return runner.run(cfg, as_of=as_of, source="csv", csv_dir=csv_dir, send_alerts=not args.no_alerts)

    return runner.run(
        cfg,
        as_of=_parse_as_of(args.as_of),
        source=args.source,
        csv_dir=args.csv_dir,
        full=args.full,
        send_alerts=not args.no_alerts,
    )


if __name__ == "__main__":
    sys.exit(main())
