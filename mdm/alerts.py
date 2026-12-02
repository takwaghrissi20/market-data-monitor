"""Format the result of a run and send it to the configured channels.

Channels are enabled by environment variables (put them in `.env`, never in git):

    Telegram : TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
    Slack    : SLACK_WEBHOOK_URL
    Email    : SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, ALERT_EMAIL_TO
"""
from __future__ import annotations

import json
import logging
import os
import smtplib
import urllib.request
from email.message import EmailMessage

from .checks import Issue, Severity

log = logging.getLogger(__name__)

MAX_LINES = 40


def max_severity(issues: list[Issue]) -> Severity | None:
    return max((i.severity for i in issues), default=None)


def format_report(issues: list[Issue], as_of: str, n_tickers: int) -> str:
    worst = max_severity(issues)
    status = "OK" if worst is None else worst.name
    lines = [f"[{status}] Market data check as of {as_of}: {n_tickers} tickers, {len(issues)} issue(s)"]
    ordered = sorted(issues, key=lambda i: (-i.severity, i.ticker, i.check, i.to_dict()["date"] or ""))
    for issue in ordered[:MAX_LINES]:
        lines.append(f"{issue.severity.name:<8} {issue.ticker:<12} {issue.check:<18} {issue.message}")
    if len(ordered) > MAX_LINES:
        lines.append(f"... and {len(ordered) - MAX_LINES} more (see the JSON report)")
    return "\n".join(lines)


def _post_json(url: str, payload: dict) -> None:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read()


def send_telegram(text: str) -> bool:
    token, chat_id = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        return False
    _post_json(
        f"https://api.telegram.org/bot{token}/sendMessage",
        {"chat_id": chat_id, "text": f"<pre>{_escape_html(text[:3900])}</pre>", "parse_mode": "HTML"},
    )
    return True


def send_slack(text: str) -> bool:
    url = os.getenv("SLACK_WEBHOOK_URL")
    if not url:
        return False
    _post_json(url, {"text": f"```{text}```"})
    return True


def send_email(subject: str, text: str) -> bool:
    host, to = os.getenv("SMTP_HOST"), os.getenv("ALERT_EMAIL_TO")
    if not (host and to):
        return False
    user = os.getenv("SMTP_USER")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user or "market-data-monitor", to
    msg.set_content(text)
    with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=15) as smtp:
        smtp.starttls()
        if user:
            smtp.login(user, os.getenv("SMTP_PASSWORD", ""))
        smtp.send_message(msg)
    return True


def _escape_html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def dispatch(text: str, subject: str) -> list[str]:
    """Send to every configured channel. A failing channel does not stop the others."""
    sent = []
    for name, send in [
        ("telegram", lambda: send_telegram(text)),
        ("slack", lambda: send_slack(text)),
        ("email", lambda: send_email(subject, text)),
    ]:
        try:
            if send():
                sent.append(name)
        except Exception as exc:  # noqa: BLE001 - alerting must never crash the run
            log.error("alert channel %s failed: %s", name, exc)
    if not sent:
        log.info("no alert channel configured (see .env.example); report printed to stdout only")
    return sent
