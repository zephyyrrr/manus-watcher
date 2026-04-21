from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

from manus_watcher.config import WatcherConfig
from manus_watcher.correlator import Correlator
from manus_watcher.events import (
    build_branch_updated_event,
    build_task_completed_event,
    build_task_error_event,
    build_task_waiting_event,
)
from manus_watcher.models import GitHubBranch, ManusTask, WatchEvent
from manus_watcher.notifications import NotificationDispatcher
from manus_watcher.providers.github import GitHubClient
from manus_watcher.providers.manus import ManusClient
from manus_watcher.state_store import StateStore


CREDENTIAL_REGEX = re.compile(
    r"\b(pat|api key|password|oauth|2fa|token|secret|aws|stripe|credential|log in|login|sign in)\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class PollSnapshot:
    tasks: list[ManusTask]
    branches_by_repo: dict[str, list[GitHubBranch]]


class WatcherDaemon:
    def __init__(self, config: WatcherConfig) -> None:
        self.config = config
        self.logger = logging.getLogger("manus_watcher")
        self.manus_client = ManusClient(config.manus)
        self.github_clients = [GitHubClient(repo) for repo in config.github_repositories]
        self.store = StateStore(config.state_db_path)
        self.correlator = Correlator()
        self.dispatcher = NotificationDispatcher(
            prompt_directory=config.prompt_directory,
            windows_toast=config.notifications.windows_toast,
            primary_repo=config.github_repositories[0] if config.github_repositories else None,
        )

    def close(self) -> None:
        self.store.close()

    def poll_once(self) -> list[WatchEvent]:
        snapshot = self._fetch_snapshot()
        events: list[WatchEvent] = []

        branches_flat = [branch for branches in snapshot.branches_by_repo.values() for branch in branches]

        for task in snapshot.tasks:
            previous = self.store.get_task_state(task.id)
            context = self.correlator.correlate_task_to_branch(task, branches_flat)
            status_changed = previous is None or previous["status"] != task.status or previous["updated_at"] != task.updated_at
            if status_changed:
                event = self._event_for_task(task, context)
                if event is not None and not self.store.has_emitted(event.dedupe_key):
                    events.append(event)
                self.store.upsert_task_state(task)

        for repository_name, branches in snapshot.branches_by_repo.items():
            for branch in branches:
                previous = self.store.get_branch_state(repository_name, branch.name)
                branch_head_changed = previous is None or previous["sha"] != branch.sha
                if branch_head_changed:
                    event = build_branch_updated_event(branch)
                    if not self.store.has_emitted(event.dedupe_key):
                        events.append(event)
                self.store.upsert_branch_state(branch)

        for event in events:
            self._emit_event(event)
        return events

    def run_forever(self) -> None:
        interval = max(5, min(self.config.manus.poll_interval_seconds, *[repo.poll_interval_seconds for repo in self.config.github_repositories]))
        self.logger.info("Starting manus-watcher loop with %s second interval", interval)
        while True:
            try:
                self.poll_once()
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # noqa: BLE001
                self.logger.exception("Polling cycle failed: %s", exc)
            time.sleep(interval)

    def _fetch_snapshot(self) -> PollSnapshot:
        tasks = self.manus_client.list_tasks()
        branches_by_repo: dict[str, list[GitHubBranch]] = {}
        for client in self.github_clients:
            branches_by_repo[client.config.full_name] = client.list_manus_branches()
        return PollSnapshot(tasks=tasks, branches_by_repo=branches_by_repo)

    def _classify_waiting_message(self, waiting_message: str, waiting_for_event_type: str) -> str:
        event_type = waiting_for_event_type.strip().lower()
        if event_type and event_type not in {"messageaskuser", "message_ask_user", "message-ask-user"}:
            return "credential-needed"
        if not waiting_message.strip():
            return "credential-needed"
        if CREDENTIAL_REGEX.search(waiting_message):
            return "credential-needed"
        return "content-question"

    def _build_waiting_event(self, task: ManusTask, context) -> WatchEvent:
        waiting_message = ""
        waiting_description = ""
        waiting_for_event_type = ""
        try:
            waiting_details = self.manus_client.get_waiting_details(task.id)
            waiting_message = waiting_details.get("combined_text", "")
            waiting_description = waiting_details.get("waiting_description", "")
            waiting_for_event_type = waiting_details.get("waiting_for_event_type", "")
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Failed to retrieve waiting details for task %s: %s", task.id, exc)
        classification = self._classify_waiting_message(waiting_message, waiting_for_event_type)
        return build_task_waiting_event(
            task,
            context,
            classification=classification,
            waiting_message=waiting_message,
            waiting_for_event_type=waiting_for_event_type,
            waiting_description=waiting_description,
        )

    def _event_for_task(self, task: ManusTask, context) -> WatchEvent | None:
        if task.status == "waiting":
            return self._build_waiting_event(task, context)
        if task.status == "error":
            return build_task_error_event(task, context)
        if task.status == "stopped":
            return build_task_completed_event(task, context)
        return None

    def _emit_event(self, event: WatchEvent) -> None:
        open_in_browser = False
        if event.event_type == "task_waiting":
            open_in_browser = self.config.notifications.open_browser_on_waiting
        elif event.event_type == "task_error":
            open_in_browser = self.config.notifications.open_browser_on_error
        elif event.event_type == "branch_updated":
            open_in_browser = self.config.notifications.open_browser_on_branch_update

        self.dispatcher.emit(event, open_in_browser=open_in_browser)
        self.store.mark_emitted(event)
