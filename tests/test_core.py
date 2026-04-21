from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from manus_watcher.config import GitHubRepoConfig
from manus_watcher.correlator import Correlator
from manus_watcher.daemon import WatcherDaemon
from manus_watcher.events import build_branch_updated_event
from manus_watcher.models import GitHubBranch, ManusTask
from manus_watcher.providers.github import GitHubClient
from manus_watcher.state_store import StateStore


class CorrelatorTests(unittest.TestCase):
    def test_correlates_task_title_to_branch(self) -> None:
        correlator = Correlator()
        task = ManusTask(
            id="task_12345678",
            status="waiting",
            created_at=1,
            updated_at=2,
            title="Build local daemon",
            task_url="https://manus.im/app/task_12345678",
        )
        branches = [
            GitHubBranch(
                repository_full_name="a-programmers-programmer/manus-watcher",
                name="manus/build-local-daemon",
                sha="abc123",
                html_url="https://github.com/a-programmers-programmer/manus-watcher/tree/manus/build-local-daemon",
            )
        ]
        context = correlator.correlate_task_to_branch(task, branches)
        self.assertIsNotNone(context)
        assert context is not None
        self.assertEqual(context.branch_name, "manus/build-local-daemon")
        self.assertGreater(context.score, 0)


class StateStoreTests(unittest.TestCase):
    def test_branch_event_is_marked_as_emitted(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "state.db"
            store = StateStore(db_path)
            branch = GitHubBranch(
                repository_full_name="a-programmers-programmer/manus-watcher",
                name="manus/example",
                sha="deadbeef",
                html_url="https://github.com/a-programmers-programmer/manus-watcher/tree/manus/example",
            )
            event = build_branch_updated_event(branch)
            self.assertFalse(store.has_emitted(event.dedupe_key))
            store.mark_emitted(event)
            self.assertTrue(store.has_emitted(event.dedupe_key))
            store.close()


class GitHubPrefixTests(unittest.TestCase):
    def test_configurable_branch_prefixes_match_multiple_prefixes(self) -> None:
        config = GitHubRepoConfig(
            owner="octocat",
            name="hello-world",
            token="token",
            branch_prefix="manus/",
            branch_prefixes=("manus/", "feat/"),
        )
        client = GitHubClient(config)
        self.assertTrue(any("manus/feature".startswith(prefix) for prefix in config.watched_branch_prefixes))
        self.assertTrue(any("feat/feature".startswith(prefix) for prefix in config.watched_branch_prefixes))
        self.assertFalse(any("fix/feature".startswith(prefix) for prefix in config.watched_branch_prefixes))
        self.assertEqual(client.compare_url("feat/feature"), "https://github.com/octocat/hello-world/compare/main...feat/feature")


class WaitingClassifierTests(unittest.TestCase):
    def test_classifier_prefers_credentials_on_keyword_match(self) -> None:
        daemon = WatcherDaemon.__new__(WatcherDaemon)
        classification = daemon._classify_waiting_message("Please provide the AWS token so I can continue.", "messageAskUser")
        self.assertEqual(classification, "credential-needed")

    def test_classifier_treats_plain_question_as_content(self) -> None:
        daemon = WatcherDaemon.__new__(WatcherDaemon)
        classification = daemon._classify_waiting_message("Should I refactor the parser or keep the current layout?", "messageAskUser")
        self.assertEqual(classification, "content-question")

    def test_classifier_defaults_to_credentials_for_non_message_waits(self) -> None:
        daemon = WatcherDaemon.__new__(WatcherDaemon)
        classification = daemon._classify_waiting_message("Approve sending the email.", "gmailSendAction")
        self.assertEqual(classification, "credential-needed")


if __name__ == "__main__":
    unittest.main()
