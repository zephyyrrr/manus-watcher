"""Tests for the autonomous daemon, classifier, gates, and status surfaces."""
from __future__ import annotations

import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import TestCase

from manus_watcher import classifier, event_log, state as state_mod, status_writer
from manus_watcher.auto_reply import gate as auto_gate, verify_ours, GateResult


# ---------------------------------------------------------------- classifier

class ClassifierTests(TestCase):
    def test_looks_blocked_real_message(self):
        msg = (
            "I'm blocked on repository access: the remote is prompting for GitHub "
            "credentials, and no token is available in the environment. Please send "
            "the inlined PAT or a working authenticated clone URL so I can continue "
            "on feat/book-journal-render-v2 at ac788850."
        )
        ok, matched = classifier.looks_blocked(msg)
        self.assertTrue(ok)
        self.assertTrue(matched)

    def test_looks_blocked_progress_message(self):
        msg = "Cloning repository... 37 objects received... processing files..."
        ok, _ = classifier.looks_blocked(msg)
        self.assertFalse(ok)

    def test_is_credential_request_pat(self):
        ok, _ = classifier.is_credential_request("please send the PAT now")
        self.assertTrue(ok)

    def test_is_credential_request_password(self):
        ok, _ = classifier.is_credential_request("what's your password?")
        self.assertTrue(ok)

    def test_is_credential_request_oauth(self):
        ok, _ = classifier.is_credential_request("give me your OAuth token")
        self.assertTrue(ok)

    def test_is_credential_request_2fa(self):
        ok, _ = classifier.is_credential_request("2FA code please")
        self.assertTrue(ok)

    def test_is_credential_request_aws(self):
        ok, _ = classifier.is_credential_request("send me your AWS access key")
        self.assertTrue(ok)

    def test_is_credential_request_content_question(self):
        # Note: current classifier is deliberately over-eager (safe default).
        # Content questions that don't use cred vocabulary should NOT classify as cred.
        ok, _ = classifier.is_credential_request("which database should I use?")
        self.assertFalse(ok)

    def test_is_credential_request_palette(self):
        ok, _ = classifier.is_credential_request("what's the preferred color palette?")
        self.assertFalse(ok)

    def test_is_credential_request_empty_defaults_credential(self):
        # Empty messages default to credential (safest — block auto-reply of Claude drafts)
        ok, _ = classifier.is_credential_request("")
        self.assertTrue(ok)

    def test_detect_credential_name_github(self):
        self.assertEqual(
            classifier.detect_credential_name("please send the GitHub PAT"),
            "github_pat",
        )

    def test_detect_credential_name_anthropic(self):
        self.assertEqual(
            classifier.detect_credential_name("need your Anthropic api key"),
            "anthropic_api_key",
        )

    def test_message_hash_stable(self):
        h1 = classifier.message_hash("t1", "hello world")
        h2 = classifier.message_hash("t1", "hello world")
        self.assertEqual(h1, h2)
        h3 = classifier.message_hash("t2", "hello world")
        self.assertNotEqual(h1, h3)


# ---------------------------------------------------------------- auto-reply gates

class AutoReplyGateTests(TestCase):
    def setUp(self):
        self.state = state_mod.default_state()

    def test_gate_rejects_when_not_ours(self):
        res = auto_gate(
            task_id="t1",
            credential_name="github_pat",
            is_ours=False,
            state=self.state,
            credentials_map={"github_pat": "manus-watcher:github_pat"},
        )
        self.assertFalse(res.ok)
        self.assertIn("not-ours", res.reason)

    def test_gate_rejects_per_task_cap(self):
        self.state["auto_replies_sent"] = {"t1": 3}
        res = auto_gate(
            task_id="t1",
            credential_name="github_pat",
            is_ours=True,
            state=self.state,
            credentials_map={"github_pat": "manus-watcher:github_pat"},
        )
        self.assertFalse(res.ok)

    def test_gate_rejects_requires_human(self):
        self.state["requires_human"] = {"t1": True}
        res = auto_gate(
            task_id="t1",
            credential_name="github_pat",
            is_ours=True,
            state=self.state,
            credentials_map={"github_pat": "manus-watcher:github_pat"},
        )
        self.assertFalse(res.ok)
        self.assertIn("poisoned", res.reason)

    def test_gate_rejects_global_cap(self):
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.state["global_reply_log"] = [now_iso] * 10
        res = auto_gate(
            task_id="t1",
            credential_name="github_pat",
            is_ours=True,
            state=self.state,
            credentials_map={"github_pat": "manus-watcher:github_pat"},
        )
        self.assertFalse(res.ok)

    def test_gate_rejects_missing_mapping(self):
        res = auto_gate(
            task_id="t1",
            credential_name="unknown_cred",
            is_ours=True,
            state=self.state,
            credentials_map={"github_pat": "manus-watcher:github_pat"},
        )
        self.assertFalse(res.ok)

    def test_gate_passes_when_all_gates_green(self):
        res = auto_gate(
            task_id="t1",
            credential_name="github_pat",
            is_ours=True,
            state=self.state,
            credentials_map={"github_pat": "manus-watcher:github_pat"},
        )
        self.assertTrue(res.ok)
        self.assertEqual(res.name, "manus-watcher:github_pat")


# ---------------------------------------------------------------- spawn-nonce verification

class VerifyOursTests(TestCase):
    def test_verify_ours_matches(self):
        state = {"spawn_nonces": {"t1": "abc123"}}
        detail = {
            "id": "t1",
            "output": [
                {"role": "user", "content": [{"type": "text", "text": "Do the thing. spawn-id:abc123"}]},
                {"role": "assistant", "content": [{"type": "output_text", "text": "sure"}]},
            ],
        }
        self.assertTrue(verify_ours(detail, state))

    def test_verify_ours_rejects_wrong_nonce(self):
        state = {"spawn_nonces": {"t1": "abc123"}}
        detail = {
            "id": "t1",
            "output": [
                {"role": "user", "content": [{"type": "text", "text": "Do the thing. spawn-id:xyz999"}]}
            ],
        }
        self.assertFalse(verify_ours(detail, state))

    def test_verify_ours_rejects_missing_nonce(self):
        state = {"spawn_nonces": {}}
        detail = {"id": "t1", "output": []}
        self.assertFalse(verify_ours(detail, state))


# ---------------------------------------------------------------- state persistence

class StateTests(TestCase):
    def test_roundtrip_save_and_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            st = state_mod.default_state()
            st["spawn_nonces"]["t1"] = "abc"
            st["auto_replies_sent"]["t1"] = 2
            state_mod.save(path, st)
            reloaded = state_mod.load(path)
            self.assertEqual(reloaded["spawn_nonces"], {"t1": "abc"})
            self.assertEqual(reloaded["auto_replies_sent"], {"t1": 2})

    def test_prune_global_reply_log(self):
        st = state_mod.default_state()
        now = datetime.now(timezone.utc)
        st["global_reply_log"] = [
            (now - timedelta(hours=2)).isoformat(timespec="seconds"),
            (now - timedelta(minutes=30)).isoformat(timespec="seconds"),
            (now - timedelta(minutes=5)).isoformat(timespec="seconds"),
        ]
        state_mod.prune_global_reply_log(st)
        self.assertEqual(len(st["global_reply_log"]), 2)  # only entries within 1h kept

    def test_global_reply_count_last_hour(self):
        st = state_mod.default_state()
        now = datetime.now(timezone.utc)
        st["global_reply_log"] = [
            (now - timedelta(hours=2)).isoformat(timespec="seconds"),
            (now - timedelta(minutes=10)).isoformat(timespec="seconds"),
        ]
        self.assertEqual(state_mod.global_reply_count_last_hour(st), 1)

    def test_record_auto_reply_increments(self):
        st = state_mod.default_state()
        state_mod.record_auto_reply(st, "t1")
        state_mod.record_auto_reply(st, "t1")
        self.assertEqual(st["auto_replies_sent"]["t1"], 2)
        self.assertEqual(len(st["global_reply_log"]), 2)


# ---------------------------------------------------------------- event log

class EventLogTests(TestCase):
    def test_emit_and_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            event_log.emit(log_dir, task_id="t1", level="info", event="auto_replied", details="count=1/3")
            event_log.emit(log_dir, task_id="t2", level="warn", event="rate_limited", details="cap reached")
            rows = event_log.tail(log_dir, n=10)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["event"], "auto_replied")
            self.assertEqual(rows[1]["level"], "warn")

    def test_invalid_level_falls_back_to_info(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            event_log.emit(log_dir, task_id="t1", level="bogus", event="ev1")
            rows = event_log.tail(log_dir, n=1)
            self.assertEqual(rows[0]["level"], "info")

    def test_details_truncated_to_500(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_dir = Path(tmp)
            event_log.emit(log_dir, task_id="t1", level="info", event="ev1", details="x" * 1000)
            rows = event_log.tail(log_dir, n=1)
            self.assertEqual(len(rows[0]["details"]), 500)


# ---------------------------------------------------------------- atomic status writer

class StatusWriterTests(TestCase):
    def test_atomic_write_and_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            data = {"daemon": {"pid": 123}, "tasks": {}}
            ok = status_writer.atomic_write_status(path, data)
            self.assertTrue(ok)
            loaded = status_writer.read_status(path)
            self.assertEqual(loaded, data)

    def test_read_status_returns_none_on_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nope.json"
            self.assertIsNone(status_writer.read_status(path))
