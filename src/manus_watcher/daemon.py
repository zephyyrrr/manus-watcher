"""Autonomous daemon. Single writer of status.json. Manages Manus task lifecycle."""
from __future__ import annotations

import json
import logging
import os
import secrets
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from manus_watcher import event_log, state as state_mod, status_writer
from manus_watcher.auto_reply import (
    gate,
    load_credentials_map,
    read_secret_from_keyring,
    send_credential_reply,
    verify_ours,
)
from manus_watcher.classifier import (
    detect_credential_name,
    is_credential_request,
    looks_blocked,
    message_hash,
)
from manus_watcher.config import WatcherConfig
from manus_watcher.providers.manus import ManusClient


DEFAULT_STATE_FILE = Path.home() / ".manus-watcher" / "state.json"
DEFAULT_STATUS_FILE = Path.home() / ".manus-watcher" / "status.json"
DEFAULT_LOG_DIR = Path.home() / ".manus-watcher" / "logs"
DEFAULT_CREDENTIALS_FILE = Path.home() / ".manus-watcher" / "credentials.json"
DAEMON_DOWN_RECOVERY_THRESHOLD_S = 120


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat(timespec="seconds")


def _latest_assistant_text(task_detail: dict[str, Any]) -> str:
    """Walk task output in reverse, return last assistant message's concatenated text."""
    output = task_detail.get("output") or []
    for msg in reversed(output):
        if not isinstance(msg, dict):
            continue
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content") or []
        if isinstance(content, list):
            parts: list[str] = []
            for c in content:
                if not isinstance(c, dict):
                    continue
                t = c.get("type")
                if t in {"output_text", "text"}:
                    parts.append(str(c.get("text", "")))
                elif c.get("text"):
                    parts.append(str(c["text"]))
            return "".join(parts).strip()
        return str(content).strip()
    return ""


class AutonomousDaemon:
    """Owns: poll, stall detection, credential auto-reply, completion detection, notifications."""

    def __init__(
        self,
        config: WatcherConfig,
        *,
        state_file: Path = DEFAULT_STATE_FILE,
        status_file: Path = DEFAULT_STATUS_FILE,
        log_dir: Path = DEFAULT_LOG_DIR,
        credentials_file: Path = DEFAULT_CREDENTIALS_FILE,
        notifier = None,
        handler_spawner = None,
    ) -> None:
        self.config = config
        self.state_file = state_file
        self.status_file = status_file
        self.log_dir = log_dir
        self.credentials_file = credentials_file
        self.manus_client = ManusClient(config.manus)
        self.logger = logging.getLogger("manus_watcher.daemon")
        self.notifier = notifier
        self.handler_spawner = handler_spawner
        self._state: dict[str, Any] = state_mod.load(state_file)
        self._last_successful_poll_at: datetime | None = None

    # ------------------------- public API -------------------------

    def register_spawn_nonce(self, task_id: str, nonce: str) -> None:
        """Call from whatever spawns tasks, to associate task_id <-> nonce."""
        self._state.setdefault("spawn_nonces", {})[task_id] = nonce
        state_mod.save(self.state_file, self._state)

    @staticmethod
    def generate_nonce() -> str:
        return secrets.token_hex(8)

    def poll_once(self) -> dict[str, Any]:
        """Run one full poll cycle. Writes status.json. Returns the status dict."""
        # Check for daemon-down-recovery before updating last_poll
        self._maybe_emit_recovery_event()

        try:
            tasks = self.manus_client.list_tasks()
        except Exception as exc:
            self.logger.exception("fetch_active_tasks failed")
            event_log.emit(self.log_dir, task_id="", level="error", event="poll_cycle_failed", details=str(exc))
            # Still write a status so readers see the daemon is alive
            status = self._build_status_shell(tasks_map={})
            status_writer.atomic_write_status(self.status_file, status)
            return status

        # Filter to statuses we care about
        active = [t for t in tasks if t.status in {"running", "stopped", "waiting", "error"}]

        task_entries: dict[str, dict[str, Any]] = {}
        credentials_map = load_credentials_map(self.credentials_file)

        for task in active:
            tid = task.id
            try:
                detail_task = self.manus_client.get_task(tid)
                # Also need the messages for content-based inspection
                waiting_details = self.manus_client.get_waiting_details(tid)
            except Exception as exc:
                self.logger.warning("detail fetch failed for %s: %s", tid, exc)
                continue

            # Build a detail-like dict so auto_reply.verify_ours can walk output
            # (ManusClient doesn't currently return the raw output array; synthesize best-effort)
            raw_detail = self._synth_raw_detail(detail_task, waiting_details)
            is_ours = verify_ours(raw_detail, self._state)
            latest_text = waiting_details.get("combined_text", "") or waiting_details.get("assistant_message", "")
            latest_text = (latest_text or "")[:5000]
            preview = latest_text[:200]

            entry: dict[str, Any] = {
                "title": detail_task.title,
                "status": detail_task.status,
                "is_ours": is_ours,
                "spawn_nonce": self._state.get("spawn_nonces", {}).get(tid, ""),
                "manus_last_message_preview": preview,
                "manus_last_message_hash": message_hash(tid, latest_text),
                "claw_last_action": "idle",
                "claw_last_action_at": _now_iso(),
                "claw_next_expected": "idle",
                "auto_replies_sent": int(self._state.get("auto_replies_sent", {}).get(tid, 0)),
                "requires_human": bool(self._state.get("requires_human", {}).get(tid, False)),
                "current_handler": None,
            }

            # Transition detection
            last_status = self._state.get("task_status_cache", {}).get(tid)
            self._state.setdefault("task_status_cache", {})[tid] = detail_task.status

            if detail_task.status == "stopped" and last_status != "stopped":
                entry["claw_last_action"] = "handler_started" if is_ours else "notified_human"
                entry["claw_next_expected"] = "polling_for_completion" if is_ours else "idle"
                event_log.emit(
                    self.log_dir,
                    task_id=tid,
                    level="info",
                    event="handler_started" if is_ours else "notified_human",
                    details=f"task completed: {detail_task.title}",
                )
                if is_ours:
                    self._spawn_handler(tid, detail_task.title)
                self._notify(
                    f"[claw] Task completed{' (ours)' if is_ours else ' (not-ours)'}: {detail_task.title}\n"
                    f"https://manus.im/app/{tid}"
                )

            elif detail_task.status == "error":
                entry["claw_last_action"] = "notified_human"
                entry["claw_next_expected"] = "awaiting_human"
                event_log.emit(self.log_dir, task_id=tid, level="error", event="notified_human", details="task errored")
                self._notify(f"[claw] Task errored: {detail_task.title}\nhttps://manus.im/app/{tid}")

            elif detail_task.status == "waiting" or (detail_task.status == "running" and latest_text):
                blocked, _ = looks_blocked(latest_text) if detail_task.status == "running" else (True, "status-waiting")
                if blocked:
                    msg_hash = message_hash(tid, latest_text)
                    already_handled = msg_hash in self._state.get("handled_msg_hashes", {}).get(tid, [])
                    if not already_handled:
                        is_cred, _ = is_credential_request(latest_text)
                        if is_cred:
                            entry["claw_last_action"] = "detected_credential_ask"
                            event_log.emit(self.log_dir, task_id=tid, level="info", event="detected_credential_ask", details=_fmt_preview(latest_text))
                            cred_name = detect_credential_name(latest_text)
                            gate_result = gate(
                                task_id=tid,
                                credential_name=cred_name,
                                is_ours=is_ours,
                                state=self._state,
                                credentials_map=credentials_map,
                            )
                            if gate_result.ok and gate_result.name:
                                secret_value = read_secret_from_keyring(gate_result.name)
                                if secret_value:
                                    sent = send_credential_reply(tid, secret_value, self.manus_client)
                                    # wipe the local reference
                                    secret_value = "\x00" * len(secret_value)  # noqa: F841
                                    if sent:
                                        state_mod.record_auto_reply(self._state, tid)
                                        new_count = int(self._state["auto_replies_sent"].get(tid, 0))
                                        if new_count >= 3:
                                            self._state.setdefault("requires_human", {})[tid] = True
                                            entry["requires_human"] = True
                                            self._notify(
                                                f"[claw] Auto-reply cap hit for task {tid} — marking requires_human\n"
                                                f"https://manus.im/app/{tid}"
                                            )
                                        entry["claw_last_action"] = "auto_replied"
                                        entry["claw_next_expected"] = "polling_for_completion"
                                        entry["auto_replies_sent"] = new_count
                                        event_log.emit(
                                            self.log_dir,
                                            task_id=tid,
                                            level="info",
                                            event="auto_replied",
                                            details=f"credential={cred_name} count={new_count}/3",
                                        )
                                    else:
                                        entry["claw_last_action"] = "rate_limited"
                                        event_log.emit(self.log_dir, task_id=tid, level="warn", event="rate_limited", details="send_credential_reply failed")
                                        self._notify(f"[claw] Auto-reply failed (send error) for {tid}; human needed")
                                else:
                                    entry["claw_last_action"] = "rate_limited"
                                    event_log.emit(self.log_dir, task_id=tid, level="warn", event="rate_limited", details=f"keyring missing for {gate_result.name}")
                                    self._notify(f"[claw] No keyring entry for {gate_result.name}; human needed on {tid}")
                            else:
                                entry["claw_last_action"] = "rate_limited"
                                event_log.emit(self.log_dir, task_id=tid, level="warn", event="rate_limited", details=gate_result.reason)
                                self._notify(
                                    f"[claw] Manus task {tid} needs credential: {cred_name or 'unknown'}\n"
                                    f"Gate blocked: {gate_result.reason}\n"
                                    f"Run: manus-reply {tid}\n"
                                    f"https://manus.im/app/{tid}"
                                )
                        else:
                            entry["claw_last_action"] = "detected_content_ask"
                            event_log.emit(self.log_dir, task_id=tid, level="info", event="detected_content_ask", details=_fmt_preview(latest_text))
                            self._notify(
                                f"[claw] Manus task {tid} has a content question:\n"
                                f"{preview}\n"
                                f"Run: manus-reply {tid}\n"
                                f"https://manus.im/app/{tid}"
                            )
                        # Record that we handled this message hash so we don't re-process next cycle
                        self._state.setdefault("handled_msg_hashes", {}).setdefault(tid, []).append(msg_hash)
                        # Trim to last 20 per task
                        self._state["handled_msg_hashes"][tid] = self._state["handled_msg_hashes"][tid][-20:]
                    else:
                        entry["claw_last_action"] = "idle"
                        entry["claw_next_expected"] = "polling_for_completion" if entry["auto_replies_sent"] > 0 else "awaiting_human"

            task_entries[tid] = entry

        # Auto-resolve: remove requires_human / spawn_nonces for completed/disappeared tasks
        currently_active_ids = {t.id for t in active}
        for cached_tid in list(self._state.get("task_status_cache", {}).keys()):
            if cached_tid not in currently_active_ids:
                # Still keep the cache entry so status transitions are detectable across restarts
                pass

        status = self._build_status_shell(task_entries)
        status["recent_events"] = event_log.tail(self.log_dir, n=50)

        state_mod.save(self.state_file, self._state)
        self._last_successful_poll_at = _now()

        ok = status_writer.atomic_write_status(self.status_file, status)
        if not ok:
            self.logger.warning("atomic status write failed; will retry next cycle")
        return status

    def run_forever(self, interval_s: int = 30) -> None:
        self.logger.info("Autonomous daemon starting (pid=%s, interval=%ds)", os.getpid(), interval_s)
        event_log.emit(self.log_dir, task_id="", level="info", event="daemon_recovery", details=f"daemon pid={os.getpid()} started")
        while True:
            try:
                self.poll_once()
            except KeyboardInterrupt:
                self.logger.info("SIGINT received; exiting")
                raise
            except Exception as exc:
                self.logger.exception("poll_once crashed")
                event_log.emit(self.log_dir, task_id="", level="error", event="poll_cycle_failed", details=str(exc))
            time.sleep(interval_s)

    # ------------------------- internals -------------------------

    def _build_status_shell(self, tasks_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
        state_mod.prune_global_reply_log(self._state)
        daemon_started = self._state.get("daemon_started_at") or _now_iso()
        return {
            "daemon": {
                "pid": os.getpid(),
                "started_at": daemon_started,
                "last_poll_at": _now_iso(),
                "poll_count": int(self._state.get("poll_count", 0)) + 1,
                "version": self._state.get("version", "dev"),
                "next_poll_at": (_now() + timedelta(seconds=30)).isoformat(timespec="seconds"),
            },
            "tasks": tasks_map,
            "recent_events": [],
            "rate_limits": {
                "auto_replies_last_hour": state_mod.global_reply_count_last_hour(self._state),
                "auto_replies_hour_window_start": (_now() - timedelta(hours=1)).isoformat(timespec="seconds"),
            },
        }

    def _synth_raw_detail(self, task, waiting_details: dict[str, Any]) -> dict[str, Any]:
        """Assemble a raw task-detail-shaped dict from our normalized task + messages."""
        user_message = waiting_details.get("user_message", "")
        assistant_message = waiting_details.get("assistant_message", "")
        output: list[dict[str, Any]] = []
        if user_message:
            output.append({"role": "user", "content": [{"type": "text", "text": user_message}]})
        if assistant_message:
            output.append({"role": "assistant", "content": [{"type": "output_text", "text": assistant_message}]})
        return {
            "id": task.id,
            "title": task.title,
            "status": task.status,
            "output": output,
        }

    def _spawn_handler(self, task_id: str, title: str) -> None:
        if self.handler_spawner:
            try:
                self.handler_spawner(task_id, title)
                return
            except Exception:
                self.logger.exception("handler_spawner failed")
                return
        # Default: spawn python scripts/render-and-score.py <task_id> if it exists
        script = Path(__file__).resolve().parents[2] / "scripts" / "render-and-score.py"
        if not script.exists():
            event_log.emit(self.log_dir, task_id=task_id, level="warn", event="handler_started", details="no handler script on disk; skipping")
            return
        try:
            subprocess.Popen(
                [sys.executable, str(script), task_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
            )
        except Exception as exc:
            self.logger.exception("handler spawn failed")
            event_log.emit(self.log_dir, task_id=task_id, level="error", event="handler_failed", details=str(exc))

    def _maybe_emit_recovery_event(self) -> None:
        """If we haven't polled in >DAEMON_DOWN_RECOVERY_THRESHOLD_S, log a recovery event."""
        status = status_writer.read_status(self.status_file)
        if not status:
            return
        last_poll_str = status.get("daemon", {}).get("last_poll_at")
        if not last_poll_str:
            return
        try:
            last = datetime.fromisoformat(last_poll_str)
        except Exception:
            return
        gap = (_now() - last).total_seconds()
        if gap > DAEMON_DOWN_RECOVERY_THRESHOLD_S:
            event_log.emit(
                self.log_dir,
                task_id="",
                level="warn",
                event="daemon_recovery",
                details=f"gap={int(gap)}s since last poll",
            )
            self._notify(f"[claw] manus-watcher recovered after {int(gap)}s outage")

    def _notify(self, text: str) -> None:
        """WhatsApp-only notifier with simple 5-min dedup."""
        if not self.notifier:
            return
        h = message_hash("notify", text)
        history: dict[str, str] = self._state.setdefault("last_whatsapp_hashes", {})
        now = _now_iso()
        # Suppress duplicate message within 5 minutes
        last_seen = history.get(h)
        if last_seen:
            try:
                if (datetime.fromisoformat(now) - datetime.fromisoformat(last_seen)).total_seconds() < 300:
                    return
            except Exception:
                pass
        try:
            self.notifier(text)
            history[h] = now
            # Cap history at 100 entries
            if len(history) > 100:
                # drop oldest half
                sorted_items = sorted(history.items(), key=lambda kv: kv[1])
                history.clear()
                history.update(dict(sorted_items[-50:]))
        except Exception:
            self.logger.exception("notifier failed")


def _fmt_preview(text: str, n: int = 120) -> str:
    t = (text or "").strip().replace("\n", " ")
    return t[:n] + ("…" if len(t) > n else "")
