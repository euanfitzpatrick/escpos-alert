import json
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from . import markdown as md
from .receipt import Receipt

ZABBIX_MACRO = re.compile(r"(?:(?:\{[A-Z][A-Z0-9_.]*\}|\*UNKNOWN\*)\s*)+")
FAILURES = {"failure", "timed_out", "startup_failure", "action_required"}


class PayloadError(ValueError):
    """The input cannot be rendered. The message is safe to return to clients."""


def parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        raise PayloadError("input is not valid JSON") from None


def _get(data: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = data.get(key)
        if value is None or value == "":
            continue
        if isinstance(value, (dict, list)):
            raise PayloadError(f"'{key}' must be a string or number")
        return str(value).strip()
    return ""


def _object(data: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(data, dict):
        raise PayloadError(f"{name} must be a JSON object")
    return data


def format_time(value: str) -> str:
    """Format ISO 8601 or Unix time as local time. Other text is kept as is."""
    if not value:
        moment = datetime.now()
    else:
        try:
            if re.fullmatch(r"\d{9,11}(\.\d+)?", value):
                moment = datetime.fromtimestamp(float(value))
            else:
                # Zabbix {EVENT.DATE} uses dots: 2026.03.14
                value = re.sub(r"^(\d{4})\.(\d\d)\.(\d\d)\b", r"\1-\2-\3", value)
                moment = datetime.fromisoformat(value)
                if moment.tzinfo:
                    moment = moment.astimezone()
        except (ValueError, OSError, OverflowError):
            return value
    return moment.strftime("%d %b %Y %H:%M:%S")


def _header(receipt: Receipt, banner: str, title: str) -> None:
    receipt.text(banner.upper(), centre=True, bold=True, invert=True, tall=True)
    receipt.blank()
    if title:
        receipt.text(title, bold=True)


def plain(text: str, receipt: Receipt) -> None:
    receipt.text(text.strip("\r\n"))


def markdown(text: str, receipt: Receipt) -> None:
    md.render(text, receipt)


def alert(data: Any, receipt: Receipt) -> None:
    data = _object(data, "alert")
    title = _get(data, "title")
    body = _get(data, "body", "message", "text")
    if not title and not body:
        raise PayloadError("'title' or 'body' is required")
    _header(receipt, _get(data, "severity", "level") or "info", title)
    receipt.text(format_time(_get(data, "timestamp", "time")))
    if source := _get(data, "source"):
        receipt.field("Source", source)
    if body:
        receipt.rule()
        receipt.text(body)
    if code := _get(data, "qr", "url"):
        receipt.blank()
        receipt.qr(code)


def zabbix(data: Any, receipt: Receipt) -> None:
    # Zabbix leaves a macro as literal text when it has no value for the event.
    data = {
        key: value for key, value in _object(data, "zabbix payload").items()
        if not (isinstance(value, str) and ZABBIX_MACRO.fullmatch(value.strip()))
    }
    name = _get(data, "name", "trigger", "subject")
    if not name:
        raise PayloadError("'name' is required")
    status = _get(data, "status", "value").lower()
    if status in {"0", "ok", "resolved", "recovery"}:
        recovered = True
    elif status in {"1", "problem"}:
        recovered = False
    else:
        raise PayloadError("'status' must be PROBLEM/RESOLVED or 1/0")

    severity = _get(data, "severity")
    if recovered:
        _header(receipt, "resolved", name)
    else:
        _header(receipt, f"problem: {severity}" if severity else "problem", name)
    receipt.rule()
    if host := _get(data, "host"):
        receipt.field("Host", host)
    if recovered and severity:
        receipt.field("Severity", severity)
    receipt.field("Started" if recovered else "Time", format_time(_get(data, "time")))
    if recovered:
        receipt.field("Resolved", format_time(_get(data, "recovery_time")))
        if duration := _get(data, "duration"):
            receipt.field("Duration", duration)
    if opdata := _get(data, "opdata"):
        receipt.field("Data", opdata)
    if event := _get(data, "event_id"):
        receipt.field("Event", event)
    if body := _get(data, "message"):
        receipt.rule()
        receipt.text(body)
    if url := _get(data, "url"):
        receipt.blank()
        receipt.qr(url)


def github(data: Any, receipt: Receipt, *, every: bool = True) -> bool:
    """Render a workflow_run event. Returns False if it should not be printed."""
    data = _object(data, "github payload")
    if data.get("action") != "completed":
        return False
    run = _object(data.get("workflow_run"), "workflow_run")
    conclusion = _get(run, "conclusion") or "unknown"
    if not every and conclusion not in FAILURES:
        return False

    _header(receipt, conclusion.replace("_", " "), _get(run, "name") or "Workflow")
    receipt.rule()
    repository = _object(data.get("repository") or {}, "repository")
    actor = _object(run.get("actor") or {}, "actor")
    commit = _object(run.get("head_commit") or {}, "head_commit")
    fields = (
        ("Repo", _get(repository, "full_name")),
        ("Branch", _get(run, "head_branch")),
        ("Commit", _get(run, "head_sha")[:7]),
        ("Actor", _get(actor, "login")),
        ("Event", _get(run, "event")),
        ("Run", _get(run, "run_number")),
        ("Time", format_time(_get(run, "updated_at"))),
    )
    for label, value in fields:
        if value:
            receipt.field(label, value)
    if message := _get(commit, "message"):
        receipt.rule()
        receipt.text(message.splitlines()[0])
    if url := _get(run, "html_url"):
        receipt.blank()
        receipt.qr(url)
    return True
