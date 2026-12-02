"""Load and validate the TOML configuration file."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Universe:
    """A group of tickers that trade on the same exchange (same holiday calendar)."""

    exchange: str
    tickers: list[str]
    check_volume: bool = True


@dataclass
class CheckSettings:
    lookback_days: int = 120            # calendar days of history to download and check
    recent_sessions: int = 5            # daily mode only reports issues dated in the last N sessions
    missing_sessions_critical: int = 5  # more missing sessions than this => CRITICAL
    flat_price_sessions: int = 3        # N identical closes in a row => stale feed
    rolling_window: int = 20            # window (sessions) for the robust volatility estimate
    robust_z_threshold: float = 6.0     # |return - median| / (1.4826 * MAD) above this => outlier
    abs_return_threshold: float = 0.15  # |simple daily return| above this => outlier
    min_volume: int = 1                 # volume below this => suspicious


@dataclass
class Config:
    universes: list[Universe]
    checks: CheckSettings = field(default_factory=CheckSettings)
    db_path: Path = Path("data/prices.db")
    report_dir: Path = Path("reports")
    min_alert_severity: str = "WARNING"

    @property
    def tickers(self) -> list[str]:
        return [t for u in self.universes for t in u.tickers]


def load_config(path: str | Path) -> Config:
    path = Path(path)
    with path.open("rb") as f:
        raw = tomllib.load(f)

    base = path.resolve().parent
    universes = [
        Universe(
            exchange=u["exchange"],
            tickers=list(u["tickers"]),
            check_volume=bool(u.get("check_volume", True)),
        )
        for u in raw.get("universe", [])
    ]
    if not universes:
        raise ValueError(f"{path}: at least one [[universe]] block is required")

    storage = raw.get("storage", {})
    alerts = raw.get("alerts", {})
    severity = alerts.get("min_severity", "WARNING").upper()
    if severity not in {"INFO", "WARNING", "CRITICAL"}:
        raise ValueError(f"{path}: alerts.min_severity must be INFO, WARNING or CRITICAL")

    return Config(
        universes=universes,
        checks=CheckSettings(**raw.get("checks", {})),
        db_path=base / storage.get("db_path", "data/prices.db"),
        report_dir=base / storage.get("report_dir", "reports"),
        min_alert_severity=severity,
    )
