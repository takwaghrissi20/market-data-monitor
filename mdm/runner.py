"""One full run: fetch -> store -> check -> report -> alert."""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import alerts
from .calendars import expected_sessions
from .checks import Issue, Severity, run_checks
from .config import Config
from .fetch import fetch_csv, fetch_yahoo
from .storage import Store

log = logging.getLogger(__name__)

# Process exit codes, so cron / a scheduler / CI can react without parsing output.
EXIT_OK, EXIT_WARNING, EXIT_CRITICAL = 0, 1, 2


def run(
    cfg: Config,
    *,
    as_of: pd.Timestamp,
    source: str = "yahoo",
    csv_dir: Path | None = None,
    full: bool = False,
    send_alerts: bool = True,
) -> int:
    t0 = time.monotonic()
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    start = as_of - pd.Timedelta(days=cfg.checks.lookback_days)
    start_day, end_day = start.tz_localize(None).normalize(), as_of.tz_localize(None).normalize()

    store = Store(cfg.db_path)
    all_issues: list[Issue] = []

    for universe in cfg.universes:
        sessions = expected_sessions(universe.exchange, start, as_of)
        log.info("%s: %d expected sessions, last finished = %s", universe.exchange, len(sessions),
                 sessions[-1].date() if len(sessions) else None)
        cutoff = sessions[-min(cfg.checks.recent_sessions, len(sessions))] if len(sessions) else None

        for ticker in universe.tickers:
            try:
                if source == "yahoo":
                    df = fetch_yahoo(ticker, start_day, end_day)
                else:
                    df = fetch_csv(ticker, csv_dir, start_day, end_day)
            except Exception as exc:  # noqa: BLE001 - one bad ticker must not stop the run
                log.error("%s: fetch failed: %s", ticker, exc)
                all_issues.append(Issue(ticker, "fetch_error", Severity.CRITICAL, f"fetch failed: {exc}"))
                continue

            # Drop today's partial bar if the session is still open.
            if len(sessions):
                df = df[df.index <= sessions[-1]]
            store.upsert_prices(ticker, df, source)

            issues = run_checks(ticker, df, sessions, cfg.checks, universe.check_volume)
            if not full and cutoff is not None:
                # Daily mode: only alert on what happened recently; --full audits the whole history.
                issues = [i for i in issues if i.date is None or i.date >= cutoff]
            log.info("%s: %d bars, %d issue(s)", ticker, len(df), len(issues))
            all_issues.extend(issues)

    worst = alerts.max_severity(all_issues)
    worst_name = worst.name if worst else "OK"
    as_of_txt = as_of.strftime("%Y-%m-%d %H:%M UTC")
    text = alerts.format_report(all_issues, as_of_txt, len(cfg.tickers))
    print(text)

    report_path = _write_json_report(cfg.report_dir, as_of, source, all_issues, worst_name)
    log.info("JSON report written to %s", report_path)

    store.record_run(
        started_at=started_at, as_of=as_of.isoformat(), source=source, n_tickers=len(cfg.tickers),
        issues=all_issues, max_severity=worst_name, duration_s=time.monotonic() - t0,
    )
    store.close()

    threshold = Severity[cfg.min_alert_severity]
    if send_alerts and worst is not None and worst >= threshold:
        sent = alerts.dispatch(text, subject=f"[{worst_name}] market data check {as_of:%Y-%m-%d}")
        log.info("alerts sent to: %s", ", ".join(sent) or "none")

    if worst == Severity.CRITICAL:
        return EXIT_CRITICAL
    if worst == Severity.WARNING:
        return EXIT_WARNING
    return EXIT_OK


def _write_json_report(report_dir: Path, as_of, source, issues, worst_name) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    path = report_dir / f"report_{as_of:%Y%m%d_%H%M}.json"
    payload = {
        "as_of": as_of.isoformat(),
        "source": source,
        "status": worst_name,
        "n_issues": len(issues),
        "issues": [i.to_dict() for i in issues],
    }
    path.write_text(json.dumps(payload, indent=2))
    return path
