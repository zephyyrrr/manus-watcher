from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path

from manus_watcher.config import GitHubRepoConfig, ManusConfig, NotificationConfig, WatcherConfig
from manus_watcher.correlator import Correlator
from manus_watcher.daemon import PollSnapshot, WatcherDaemon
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


class DummyDispatcher:
    def __init__(self) -> None:
        self.events = []

    def emit(self, event, *, open_in_browser: bool) -> None:
        self.events.append((event, open_in_browser))


class StubManusClient:
    def __init__(self, waiting_details_by_task_id: dict[str, dict]) -> None:
        self.waiting_details_by_task_id = waiting_details_by_task_id

    def get_waiting_details(self, task_id: str) -> dict:
        return self.waiting_details_by_task_id[task_id]


class RunningTaskBlockDetectionTests(unittest.TestCase):
    def _build_daemon(self, temp_dir: str, waiting_details_by_task_id: dict[str, dict], snapshots: list[PollSnapshot]) -> WatcherDaemon:
        daemon = WatcherDaemon.__new__(WatcherDaemon)
        daemon.config = WatcherConfig(
            manus=ManusConfig(api_key="test-key"),
            github_repositories=[],
            notifications=NotificationConfig(
                open_browser_on_waiting=False,
                open_browser_on_branch_update=False,
                open_browser_on_error=False,
                windows_toast=False,
            ),
            state_db_path=Path(temp_dir) / "state.db",
            prompt_directory=Path(temp_dir) / "prompts",
            log_directory=Path(temp_dir) / "logs",
        )
        daemon.logger = logging.getLogger("manus_watcher_tests")
        daemon.manus_client = StubManusClient(waiting_details_by_task_id)
        daemon.github_clients = []
        daemon.store = StateStore(daemon.config.state_db_path)
        daemon.correlator = Correlator()
        daemon.dispatcher = DummyDispatcher()
        snapshot_iter = iter(snapshots)
        daemon._fetch_snapshot = lambda: next(snapshot_iter)
        return daemon

    @staticmethod
    def _task(*, updated_at: int) -> ManusTask:
        return ManusTask(
            id="task_running_block",
            status="running",
            created_at=1,
            updated_at=updated_at,
            title="Clone the private repository",
            task_url="https://manus.im/app/task_running_block",
        )

    def test_running_task_emits_waiting_event_for_new_blocking_assistant_message(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            current_task = self._task(updated_at=20)
            daemon = self._build_daemon(
                temp_dir,
                waiting_details_by_task_id={
                    current_task.id: {
                        "combined_text": "I'm blocked because git clone is asking for a username and password.",
                        "assistant_message": "I'm blocked because git clone is asking for a username and password.",
                        "assistant_signature": "assistant:git-clone-auth",
                        "assistant_index": 0,
                        "user_index": -1,
                        "waiting_description": "",
                        "waiting_for_event_type": "",
                    }
                },
                snapshots=[PollSnapshot(tasks=[current_task], branches_by_repo={})],
            )
            daemon.store.upsert_task_state(self._task(updated_at=10))

            events = daemon.poll_once()

            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].event_type, "task_waiting")
            self.assertTrue(events[0].metadata["detected_while_running"])
            self.assertEqual(events[0].metadata["classification"], "credential-needed")
            self.assertEqual(events[0].dedupe_key, "task_waiting:task_running_block:assistant:git-clone-auth")
            daemon.close()

    def test_running_task_does_not_emit_waiting_event_for_plain_progress_message(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            current_task = self._task(updated_at=20)
            daemon = self._build_daemon(
                temp_dir,
                waiting_details_by_task_id={
                    current_task.id: {
                        "combined_text": "I finished the parser changes and I am now running the test suite.",
                        "assistant_message": "I finished the parser changes and I am now running the test suite.",
                        "assistant_signature": "assistant:progress-update",
                        "assistant_index": 0,
                        "user_index": -1,
                        "waiting_description": "",
                        "waiting_for_event_type": "",
                    }
                },
                snapshots=[PollSnapshot(tasks=[current_task], branches_by_repo={})],
            )
            daemon.store.upsert_task_state(self._task(updated_at=10))

            events = daemon.poll_once()

            self.assertEqual(events, [])
            daemon.close()

    def test_running_task_block_dedupes_by_assistant_message_signature(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            first_task = self._task(updated_at=20)
            second_task = self._task(updated_at=30)
            daemon = self._build_daemon(
                temp_dir,
                waiting_details_by_task_id={
                    first_task.id: {
                        "combined_text": "I'm blocked because git clone is asking for a username and password.",
                        "assistant_message": "I'm blocked because git clone is asking for a username and password.",
                        "assistant_signature": "assistant:git-clone-auth",
                        "assistant_index": 0,
                        "user_index": -1,
                        "waiting_description": "",
                        "waiting_for_event_type": "",
                    }
                },
                snapshots=[
                    PollSnapshot(tasks=[first_task], branches_by_repo={}),
                    PollSnapshot(tasks=[second_task], branches_by_repo={}),
                ],
            )
            daemon.store.upsert_task_state(self._task(updated_at=10))

            first_events = daemon.poll_once()
            second_events = daemon.poll_once()

            self.assertEqual(len(first_events), 1)
            self.assertEqual(second_events, [])
            daemon.close()


if __name__ == "__main__":
    unittest.main()
