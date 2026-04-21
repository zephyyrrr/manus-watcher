from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(slots=True)
class ManusTask:
    id: str
    status: str
    created_at: int
    updated_at: int
    title: str
    task_url: str | None
    credit_usage: int | None = None
    task_type: str | None = None
    created_by_api_key_name: str | None = None

    @property
    def updated_datetime(self) -> datetime:
        return datetime.fromtimestamp(self.updated_at, tz=timezone.utc)


@dataclass(slots=True)
class GitHubBranch:
    repository_full_name: str
    name: str
    sha: str
    html_url: str
    compare_url: str | None = None
    updated_at: datetime | None = None


@dataclass(slots=True)
class CorrelatedContext:
    repository_full_name: str | None = None
    branch_name: str | None = None
    reason: str | None = None
    score: float = 0.0
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class WatchEvent:
    event_type: str
    dedupe_key: str
    title: str
    body: str
    severity: str
    task: ManusTask | None = None
    branch: GitHubBranch | None = None
    context: CorrelatedContext | None = None
    action_url: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
