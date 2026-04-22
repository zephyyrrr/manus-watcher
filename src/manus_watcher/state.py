"""Persistent state for the autonomous daemon (separate from legacy state_store.py)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


STATE_SCHEMA_VERSION = 1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def default_state() -> dict[str, Any]:
    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "daemon_started_at": _now(),
        "last_poll_at": None,
        "poll_count": 0,
        "version": "a3f9c2e",
        "spawn_nonces": {},          # task_id -> nonce string
        "task_status_cache": {},     # task_id -> last known status
        "auto_replies_sent": {},     # task_id -> count
        "requires_human": {},        # task_id -> bool (once True, stays True)
        "handled_msg_hashes": {},    # task_id -> list of hashes already handled
        "global_reply_log": [],      # list of ISO timestamps of last N auto-replies (for 1h sliding window)
        "last_whatsapp_hashes": {},  # dedup key -> timestamp
    }


def load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return default_state()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default_state()
    # Merge in any missing keys (forward-compat)
    merged = default_state()
    merged.update(raw)
    merged["schema_version"] = STATE_SCHEMA_VERSION
    # Ensure nested dicts exist
    for key in ("spawn_nonces", "task_status_cache", "auto_replies_sent", "requires_human", "handled_msg_hashes", "last_whatsapp_hashes"):
        merged.setdefault(key, {})
    merged.setdefault("global_reply_log", [])
    return merged


def save(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, default=str), encoding="utf-8")
    try:
        tmp.replace(path)
    except PermissionError:
        # Mirror the atomic-write retry approach — one retry is enough here
        import time
        time.sleep(0.1)
        tmp.replace(path)


def prune_global_reply_log(state: dict[str, Any]) -> None:
    """Remove reply timestamps older than 1 hour."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=1)
    pruned: list[str] = []
    for iso in state.get("global_reply_log", []):
        try:
            if datetime.fromisoformat(iso) >= cutoff:
                pruned.append(iso)
        except Exception:
            continue
    state["global_reply_log"] = pruned


def global_reply_count_last_hour(state: dict[str, Any]) -> int:
    prune_global_reply_log(state)
    return len(state.get("global_reply_log", []))


def record_auto_reply(state: dict[str, Any], task_id: str) -> None:
    prune_global_reply_log(state)
    state["global_reply_log"].append(_now())
    counts = state.setdefault("auto_replies_sent", {})
    counts[task_id] = int(counts.get(task_id, 0)) + 1
