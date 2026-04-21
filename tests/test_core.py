from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from manus_watcher.correlator import Correlator
from manus_watcher.events import build_branch_updated_event
from manus_watcher.models import GitHubBranch, ManusTask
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


if __name__ == "__main__":
    unittest.main()
