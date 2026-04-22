"""WhatsApp notifier — uses OpenClaw gateway HTTP if available, falls back to logging only."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path


OPENCLAW_GATEWAY_URL = os.environ.get("OPENCLAW_GATEWAY_URL", "ws://127.0.0.1:18789")
_CONFIG_FILE = Path.home() / ".manus-watcher" / "notify-target.txt"


def _resolve_default_target() -> str:
    # Priority: env var > config file > fallback
    env_val = os.environ.get("MANUS_WATCHER_NOTIFY_TARGET")
    if env_val:
        return env_val.strip()
    if _CONFIG_FILE.exists():
        try:
            val = _CONFIG_FILE.read_text(encoding="utf-8").strip()
            if val:
                return val
        except Exception:
            pass
    return "+19173737277"


DEFAULT_TARGET = _resolve_default_target()


def send_whatsapp(text: str, *, target: str = DEFAULT_TARGET) -> bool:
    """Best-effort WhatsApp via the openclaw CLI (which speaks to the gateway).

    Returns True on success. Never raises.
    """
    logger = logging.getLogger("manus_watcher.notify")
    # Resolve openclaw executable (Windows: looks for .cmd/.exe/.ps1)
    openclaw_bin = shutil.which("openclaw") or shutil.which("openclaw.cmd") or shutil.which("openclaw.exe")
    if not openclaw_bin:
        logger.warning("openclaw CLI not on PATH; falling back to console")
        logger.warning("[FALLBACK-NOTIFY] %s", text[:500])
        return False
    try:
        # Fire-and-forget background send — the openclaw CLI opens a WS
        # handshake with the gateway which can take a few seconds, but we
        # don't need to block the daemon loop waiting for confirmation.
        creationflags = 0
        if sys.platform == "win32":
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        subprocess.Popen(
            [openclaw_bin, "message", "send", "--channel", "whatsapp", "--target", target, "-m", text],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
            close_fds=True,
        )
        logger.info("whatsapp send dispatched (%d chars) -> %s", len(text), target)
        return True
    except FileNotFoundError:
        logger.warning("openclaw subprocess missing; falling back to console")
    except Exception:
        logger.exception("notify failed")

    logger.warning("[FALLBACK-NOTIFY] %s", text[:500])
    return False


def make_notifier(target: str = DEFAULT_TARGET):
    """Return a callable(text: str) -> None that sends via WhatsApp."""
    def _notify(text: str) -> None:
        send_whatsapp(text, target=target)
    return _notify
