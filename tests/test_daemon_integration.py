"""End-to-end daemon tests using mocked ManusClient."""
from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from manus_watcher import state as state_mod
from manus_watcher.daemon import AutonomousDaemon
from manus_watcher.models import ManusTask


def _make_task(
    task_id: str,
    status: str = "running",
    title: str = "Test task",
    updated_at: int = 1000,
) -> ManusTask:
    return ManusTask(
        id=task_id,
        status=status,
        created_at=1000,
        updated_at=updated_at,
        title=title,
        task_url=f"https://manus.im/app/{task_id}",
        credit_usage=0,
        task_type=None,
        created_by_api_key_name=None,
    )


def _waiting_details(assistant_text: str = "", user_text: str = "") -> dict:
    return {
        "waiting_description": assistant_text,
        "waiting_for_event_type": "",
        "assistant_message": assistant_text,
        "assistant_signature": "sig1",
        "assistant_index": 0,
        "user_message": user_text,
        "user_index": 1,
        "combined_text": assistant_text,
    }


class DaemonIntegrationTest(TestCase):
    def setUp(self):
        # Minimal config shim
        self.cfg = SimpleNamespace(
            manus=SimpleNamespace(
                api_key="test-key",
                base_url="https://api.manus.ai",
                poll_interval_seconds=30,
                recent_task_limit=50,
                scope="standard",
            ),
            github_repositories=[],
        )
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmpdir.name)
        self.state_file = self.tmp / "state.json"
        self.status_file = self.tmp / "status.json"
        self.log_dir = self.tmp / "logs"
        self.creds_file = self.tmp / "credentials.json"
        self.creds_file.write_text('{"github_pat": "manus-watcher:github_pat"}', encoding="utf-8")
        self.notifier = MagicMock()
        self.handler_spawner = MagicMock()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _make_daemon(self):
        with patch("manus_watcher.daemon.ManusClient") as mc:
            # Build the daemon; we'll replace the client methods in each test
            daemon = AutonomousDaemon(
                self.cfg,
                state_file=self.state_file,
                status_file=self.status_file,
                log_dir=self.log_dir,
                credentials_file=self.creds_file,
                notifier=self.notifier,
                handler_spawner=self.handler_spawner,
            )
            # Give the mock a fresh manus_client
            daemon.manus_client = mc.return_value
        return daemon

    # --- Test (a) running-but-blocked with credential request, ours ------------

    def test_auto_replies_when_all_gates_pass(self):
        daemon = self._make_daemon()
        # Register spawn nonce BEFORE the task appears
        daemon.register_spawn_nonce("t_auto", "nonce_auto")
        # Re-mock manus_client after register_spawn_nonce (register saved state)
        daemon.manus_client.list_tasks.return_value = [_make_task("t_auto", status="running")]
        daemon.manus_client.get_task.return_value = _make_task("t_auto", status="running")
        daemon.manus_client.get_waiting_details.return_value = _waiting_details(
            assistant_text="I'm blocked. Please send the GitHub PAT so I can clone.",
            user_text="Do the thing. spawn-id:nonce_auto",
        )

        with patch("manus_watcher.daemon.send_credential_reply", return_value=True) as send_mock, \
             patch("manus_watcher.daemon.read_secret_from_keyring", return_value="ghp_fake"):
            status = daemon.poll_once()

        self.assertIn("t_auto", status["tasks"])
        entry = status["tasks"]["t_auto"]
        self.assertTrue(entry["is_ours"])
        self.assertEqual(entry["claw_last_action"], "auto_replied")
        self.assertEqual(entry["auto_replies_sent"], 1)
        self.assertFalse(entry["requires_human"])
        send_mock.assert_called_once()
        # Should NOT have notified for an auto-handled credential ask
        whatsapps = [call for call in self.notifier.call_args_list if "auto_replied" in str(call).lower() or "cap hit" in str(call)]
        # Verify no notification was sent just for the auto-reply event
        self.notifier.assert_not_called()

    # --- Test (b) completion triggers handler ------------------------------

    def test_completion_triggers_handler_and_notifies(self):
        daemon = self._make_daemon()
        daemon.register_spawn_nonce("t_done", "nonce_done")
        daemon.manus_client.list_tasks.return_value = [_make_task("t_done", status="stopped")]
        daemon.manus_client.get_task.return_value = _make_task("t_done", status="stopped")
        daemon.manus_client.get_waiting_details.return_value = _waiting_details(
            assistant_text="Done!",
            user_text="Do the thing. spawn-id:nonce_done",
        )

        status = daemon.poll_once()

        entry = status["tasks"]["t_done"]
        self.assertEqual(entry["status"], "stopped")
        self.assertTrue(entry["is_ours"])
        self.assertEqual(entry["claw_last_action"], "handler_started")
        self.handler_spawner.assert_called_once_with("t_done", entry["title"])
        self.notifier.assert_called()

    # --- Test (c) restart idempotency: no double-reply ---------------------

    def test_restart_does_not_double_reply(self):
        daemon1 = self._make_daemon()
        daemon1.register_spawn_nonce("t_restart", "nonce_restart")
        daemon1.manus_client.list_tasks.return_value = [_make_task("t_restart", status="running")]
        daemon1.manus_client.get_task.return_value = _make_task("t_restart", status="running")
        daemon1.manus_client.get_waiting_details.return_value = _waiting_details(
            assistant_text="Please provide GitHub PAT.",
            user_text="spawn-id:nonce_restart",
        )

        with patch("manus_watcher.daemon.send_credential_reply", return_value=True), \
             patch("manus_watcher.daemon.read_secret_from_keyring", return_value="ghp_fake"):
            daemon1.poll_once()

        # Simulate restart: new daemon instance, same files
        daemon2 = self._make_daemon()
        daemon2.manus_client.list_tasks.return_value = [_make_task("t_restart", status="running")]
        daemon2.manus_client.get_task.return_value = _make_task("t_restart", status="running")
        daemon2.manus_client.get_waiting_details.return_value = _waiting_details(
            assistant_text="Please provide GitHub PAT.",  # SAME message
            user_text="spawn-id:nonce_restart",
        )

        with patch("manus_watcher.daemon.send_credential_reply", return_value=True) as send_mock, \
             patch("manus_watcher.daemon.read_secret_from_keyring", return_value="ghp_fake"):
            status = daemon2.poll_once()

        # Second daemon must not re-send (hash dedup via handled_msg_hashes)
        send_mock.assert_not_called()
        entry = status["tasks"]["t_restart"]
        self.assertEqual(entry["auto_replies_sent"], 1)  # unchanged from first daemon

    # --- Test (d) 4th ask poisoning -----------------------------------------

    def test_fourth_ask_poisons_task_and_notifies(self):
        daemon = self._make_daemon()
        daemon.register_spawn_nonce("t_poison", "nonce_poison")
        # Seed state: already auto-replied 3 times
        daemon._state["auto_replies_sent"] = {"t_poison": 3}

        daemon.manus_client.list_tasks.return_value = [_make_task("t_poison", status="running")]
        daemon.manus_client.get_task.return_value = _make_task("t_poison", status="running")
        daemon.manus_client.get_waiting_details.return_value = _waiting_details(
            assistant_text="Please send PAT again.",
            user_text="spawn-id:nonce_poison",
        )

        with patch("manus_watcher.daemon.send_credential_reply", return_value=True) as send_mock:
            status = daemon.poll_once()

        send_mock.assert_not_called()
        entry = status["tasks"]["t_poison"]
        self.assertEqual(entry["claw_last_action"], "rate_limited")
        self.notifier.assert_called()

    # --- Test (e) silent on auto-handled credential (already covered in test (a))

    # --- Test not-ours stall notifies human -----------------------------------

    def test_not_ours_stall_notifies_human(self):
        daemon = self._make_daemon()
        # No spawn nonce registered for t_stranger
        daemon.manus_client.list_tasks.return_value = [_make_task("t_stranger", status="running")]
        daemon.manus_client.get_task.return_value = _make_task("t_stranger", status="running")
        daemon.manus_client.get_waiting_details.return_value = _waiting_details(
            assistant_text="Please send PAT.",
            user_text="Some other prompt",
        )

        status = daemon.poll_once()

        entry = status["tasks"]["t_stranger"]
        self.assertFalse(entry["is_ours"])
        self.assertEqual(entry["claw_last_action"], "rate_limited")
        self.notifier.assert_called()

    # --- Test progress messages don't fire anything ----------------------

    def test_progress_message_does_not_trigger(self):
        daemon = self._make_daemon()
        daemon.register_spawn_nonce("t_progress", "nonce_progress")
        daemon.manus_client.list_tasks.return_value = [_make_task("t_progress", status="running")]
        daemon.manus_client.get_task.return_value = _make_task("t_progress", status="running")
        daemon.manus_client.get_waiting_details.return_value = _waiting_details(
            assistant_text="Cloning repository... processing 37 objects...",
            user_text="spawn-id:nonce_progress",
        )

        status = daemon.poll_once()
        entry = status["tasks"]["t_progress"]
        self.assertEqual(entry["claw_last_action"], "idle")
        self.notifier.assert_not_called()
