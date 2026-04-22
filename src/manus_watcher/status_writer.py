"""Atomic status.json writer. Daemon is sole writer."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any


def atomic_write_status(path: Path, status: dict[str, Any], *, retries: int = 5, backoff_s: float = 0.05) -> bool:
    """Write status.json atomically. Returns True on success, False on give-up (never raises).

    On Windows, rename-over-existing can EPERM if AV or reader has a handle. We retry
    with exponential-ish backoff; giving up is safe because the next cycle will retry.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    payload = json.dumps(status, indent=2, default=str)
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, path)
            return True
        except PermissionError as exc:
            last_err = exc
            time.sleep(backoff_s * (attempt + 1))
        except OSError as exc:
            last_err = exc
            time.sleep(backoff_s * (attempt + 1))
    # Give up silently; caller may log. Leave tmp file for next cycle to clean.
    try:
        tmp.unlink(missing_ok=True)  # type: ignore[arg-type]
    except Exception:
        pass
    return False


def read_status(path: Path) -> dict[str, Any] | None:
    """Best-effort read. Returns None on any error (file missing, partial write, JSON decode)."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
