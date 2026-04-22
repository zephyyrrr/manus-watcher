"""Append-only JSONL event log. Handlers push; daemon tails."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


VALID_LEVELS = {"info", "warn", "error"}
VALID_ACTIONS = {
    "idle",
    "detected_stall",
    "detected_credential_ask",
    "detected_content_ask",
    "auto_replied",
    "rate_limited",
    "notified_human",
    "handler_started",
    "handler_progress",
    "handler_completed",
    "handler_failed",
    "integrated",
    "daemon_recovery",
    "poll_cycle_failed",
    "phase_change",
    "score_computed",
}
VALID_PHASES = {
    "queued",
    "cloning",
    "syncing_ue5",
    "building_msvc",
    "rendering",
    "scoring",
    "alerting",
    "done",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _path_for(log_dir: Path) -> Path:
    """Current day's log file (rotates at UTC midnight)."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return log_dir / f"events-{stamp}.log"


def emit(log_dir: Path, *, task_id: str, level: str, event: str, details: str = "") -> None:
    """Append a single event. Never raises in normal conditions."""
    if level not in VALID_LEVELS:
        level = "info"
    log_dir.mkdir(parents=True, exist_ok=True)
    row = {
        "ts": _now(),
        "task_id": task_id or "",
        "level": level,
        "event": event,
        "details": (details or "")[:500],
    }
    path = _path_for(log_dir)
    try:
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except Exception:
        # Best-effort; never crash the caller.
        pass


def tail(log_dir: Path, n: int = 200) -> list[dict[str, Any]]:
    """Return up to n most-recent events across today + yesterday's log."""
    today = _path_for(log_dir)
    yesterday_path = None
    try:
        y = datetime.now(timezone.utc)
        y = y.replace(hour=0, minute=0, second=0, microsecond=0)
        yesterday_stamp = (y.fromordinal(y.toordinal() - 1)).strftime("%Y-%m-%d")
        yesterday_path = log_dir / f"events-{yesterday_stamp}.log"
    except Exception:
        pass

    files: list[Path] = []
    if yesterday_path and yesterday_path.exists():
        files.append(yesterday_path)
    if today.exists():
        files.append(today)

    rows: list[dict[str, Any]] = []
    for f in files:
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
        except Exception:
            continue

    return rows[-n:]
