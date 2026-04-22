"""Auto-reply gates + keyring-backed credential delivery."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from manus_watcher import state as state_mod


DEFAULT_CREDENTIALS_PATH = Path.home() / ".manus-watcher" / "credentials.json"
MAX_PER_TASK = 3
MAX_GLOBAL_PER_HOUR = 10


class GateResult:
    def __init__(self, ok: bool, reason: str = "", name: str | None = None) -> None:
        self.ok = ok
        self.reason = reason
        self.name = name


def load_credentials_map(path: Path = DEFAULT_CREDENTIALS_PATH) -> dict[str, str]:
    """credentials.json shape: {"github_pat": "manus-watcher:github_pat", ...}

    Maps logical credential name to a keyring identifier (service:username).
    Never contains the secret itself.
    """
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return {str(k): str(v) for k, v in data.items() if isinstance(v, str)}
    except Exception:
        return {}


def verify_ours(task_detail: dict[str, Any], state: dict[str, Any]) -> bool:
    """Check if spawn-id:<nonce> appears in the original user prompt for this task."""
    tid = task_detail.get("id")
    if not tid:
        return False
    expected_nonce = state.get("spawn_nonces", {}).get(tid)
    if not expected_nonce:
        return False
    # Task detail output is a list of messages; first user message is the original prompt.
    output = task_detail.get("output") or []
    for msg in output:
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "user":
            content = msg.get("content") or []
            if isinstance(content, list):
                text_parts = []
                for c in content:
                    if isinstance(c, dict):
                        text_parts.append(str(c.get("text", "")))
                text = "".join(text_parts)
            else:
                text = str(content)
            if f"spawn-id:{expected_nonce}" in text:
                return True
    return False


def gate(
    *,
    task_id: str,
    credential_name: str | None,
    is_ours: bool,
    state: dict[str, Any],
    credentials_map: dict[str, str],
) -> GateResult:
    """Run all 5 gates. Return (ok, reason). If ok, reason contains keyring_ref."""
    if not is_ours:
        return GateResult(False, "not-ours (no spawn-nonce match)")
    if state.get("requires_human", {}).get(task_id, False):
        return GateResult(False, "task permanently poisoned (requires_human=True)")
    per_task = int(state.get("auto_replies_sent", {}).get(task_id, 0))
    if per_task >= MAX_PER_TASK:
        return GateResult(False, f"per-task cap reached ({per_task}/{MAX_PER_TASK})")
    global_count = state_mod.global_reply_count_last_hour(state)
    if global_count >= MAX_GLOBAL_PER_HOUR:
        return GateResult(False, f"global hourly cap reached ({global_count}/{MAX_GLOBAL_PER_HOUR})")
    if not credential_name:
        return GateResult(False, "could not identify which credential was requested")
    keyring_ref = credentials_map.get(credential_name)
    if not keyring_ref:
        return GateResult(False, f"no credentials.json mapping for '{credential_name}'")
    return GateResult(True, reason="gates-passed", name=keyring_ref)


def read_secret_from_keyring(keyring_ref: str) -> str | None:
    """Read a secret from the OS keyring. keyring_ref = 'service:username'."""
    try:
        import keyring  # type: ignore
    except ImportError:
        logging.getLogger("manus_watcher").error("keyring package not installed; cannot auto-reply")
        return None
    if ":" not in keyring_ref:
        return None
    service, username = keyring_ref.split(":", 1)
    try:
        return keyring.get_password(service, username)
    except Exception:
        return None


def send_credential_reply(task_id: str, credential_value: str, manus_client) -> bool:
    """Post /v2/task.sendMessage with the credential. Wipe the value on return."""
    from manus_watcher.reply import _build_documented_payload, DOCUMENTED_SEND_MESSAGE_PATH

    message_text = f"Credential provided:\n\n{credential_value}\n\nPlease proceed with the task."
    try:
        response = manus_client.session.post(
            manus_client._url(DOCUMENTED_SEND_MESSAGE_PATH),
            json=_build_documented_payload(task_id, message_text),
            timeout=20,
        )
        response.raise_for_status()
        return True
    except Exception as exc:
        logging.getLogger("manus_watcher").error("Failed to send credential reply to %s: %s", task_id, exc)
        return False
    finally:
        # Best-effort wipe
        message_text = ""  # noqa: F841
