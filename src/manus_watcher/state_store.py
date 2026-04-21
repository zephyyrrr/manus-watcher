from __future__ import annotations

import sqlite3
from pathlib import Path

from manus_watcher.models import GitHubBranch, ManusTask, WatchEvent


class StateStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.db_path)
        self.connection.row_factory = sqlite3.Row
        self._initialize()

    def _initialize(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS task_state (
                task_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                updated_at INTEGER NOT NULL,
                title TEXT NOT NULL,
                task_url TEXT
            );

            CREATE TABLE IF NOT EXISTS branch_state (
                repository_full_name TEXT NOT NULL,
                branch_name TEXT NOT NULL,
                sha TEXT NOT NULL,
                html_url TEXT NOT NULL,
                compare_url TEXT,
                PRIMARY KEY (repository_full_name, branch_name)
            );

            CREATE TABLE IF NOT EXISTS emitted_event (
                dedupe_key TEXT PRIMARY KEY,
                emitted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                event_type TEXT NOT NULL,
                severity TEXT NOT NULL,
                title TEXT NOT NULL
            );
            """
        )
        self.connection.commit()

    def get_task_state(self, task_id: str) -> sqlite3.Row | None:
        cursor = self.connection.execute(
            "SELECT task_id, status, updated_at, title, task_url FROM task_state WHERE task_id = ?",
            (task_id,),
        )
        return cursor.fetchone()

    def upsert_task_state(self, task: ManusTask) -> None:
        self.connection.execute(
            """
            INSERT INTO task_state (task_id, status, updated_at, title, task_url)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                status = excluded.status,
                updated_at = excluded.updated_at,
                title = excluded.title,
                task_url = excluded.task_url
            """,
            (task.id, task.status, task.updated_at, task.title, task.task_url),
        )
        self.connection.commit()

    def get_branch_state(self, repository_full_name: str, branch_name: str) -> sqlite3.Row | None:
        cursor = self.connection.execute(
            """
            SELECT repository_full_name, branch_name, sha, html_url, compare_url
            FROM branch_state
            WHERE repository_full_name = ? AND branch_name = ?
            """,
            (repository_full_name, branch_name),
        )
        return cursor.fetchone()

    def upsert_branch_state(self, branch: GitHubBranch) -> None:
        self.connection.execute(
            """
            INSERT INTO branch_state (repository_full_name, branch_name, sha, html_url, compare_url)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(repository_full_name, branch_name) DO UPDATE SET
                sha = excluded.sha,
                html_url = excluded.html_url,
                compare_url = excluded.compare_url
            """,
            (
                branch.repository_full_name,
                branch.name,
                branch.sha,
                branch.html_url,
                branch.compare_url,
            ),
        )
        self.connection.commit()

    def has_emitted(self, dedupe_key: str) -> bool:
        cursor = self.connection.execute(
            "SELECT 1 FROM emitted_event WHERE dedupe_key = ?",
            (dedupe_key,),
        )
        return cursor.fetchone() is not None

    def mark_emitted(self, event: WatchEvent) -> None:
        self.connection.execute(
            """
            INSERT OR IGNORE INTO emitted_event (dedupe_key, event_type, severity, title)
            VALUES (?, ?, ?, ?)
            """,
            (event.dedupe_key, event.event_type, event.severity, event.title),
        )
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()
