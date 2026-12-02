"""End-to-end: demo data -> runner -> SQLite + JSON report + exit code."""
import json
import sqlite3

import pandas as pd

from mdm import demo, runner
from mdm.config import CheckSettings, Config, Universe

AS_OF = pd.Timestamp("2026-11-20 23:59", tz="UTC")


def test_demo_end_to_end(tmp_path, capsys):
    csv_dir = tmp_path / "csv"
    tickers = demo.generate(csv_dir, AS_OF, lookback_days=120)
    cfg = Config(
        universes=[Universe(demo.EXCHANGE, tickers)],
        checks=CheckSettings(),
        db_path=tmp_path / "test.db",
        report_dir=tmp_path / "reports",
    )

    code = runner.run(cfg, as_of=AS_OF, source="csv", csv_dir=csv_dir, send_alerts=False)
    assert code == runner.EXIT_CRITICAL

    report = json.loads(next((tmp_path / "reports").glob("*.json")).read_text())
    found = {(i["ticker"], i["check"]) for i in report["issues"]}
    assert ("DEMO_STALE", "stale_data") in found
    assert ("DEMO_GAP", "missing_session") in found
    assert ("DEMO_SPIKE", "return_outlier") in found
    assert ("DEMO_FLAT", "flat_price") in found
    assert ("DEMO_BADBAR", "ohlc_inconsistent") in found
    assert ("DEMO_BADBAR", "missing_value") in found
    assert not any(t == "DEMO_OK" for t, _ in found)

    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT COUNT(DISTINCT ticker) FROM prices").fetchone()[0] == len(tickers)
        assert conn.execute("SELECT max_severity FROM runs").fetchone()[0] == "CRITICAL"
        assert conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0] == report["n_issues"]

    assert "[CRITICAL]" in capsys.readouterr().out
