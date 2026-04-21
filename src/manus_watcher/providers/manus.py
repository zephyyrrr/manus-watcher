from __future__ import annotations

from typing import Any

import requests

from manus_watcher.config import ManusConfig
from manus_watcher.models import ManusTask


class ManusClient:
    def __init__(self, config: ManusConfig, session: requests.Session | None = None) -> None:
        self.config = config
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "x-manus-api-key": config.api_key,
                "Accept": "application/json",
                "User-Agent": "manus-watcher/0.1.0",
            }
        )

    def _url(self, path: str) -> str:
        return f"{self.config.base_url.rstrip('/')}{path}"

    def list_tasks(self) -> list[ManusTask]:
        params = {
            "limit": min(self.config.recent_task_limit, 100),
            "order": "desc",
            "scope": self.config.scope,
        }
        response = self.session.get(self._url("/v2/task.list"), params=params, timeout=20)
        response.raise_for_status()
        payload = response.json()
        items = payload.get("data", [])
        return [self._normalize_task(item) for item in items if isinstance(item, dict)]

    def get_task(self, task_id: str) -> ManusTask:
        response = self.session.get(
            self._url("/v2/task.detail"),
            params={"task_id": task_id},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        task = payload.get("task")
        if not isinstance(task, dict):
            raise RuntimeError(f"Task detail payload missing task object for {task_id}")
        return self._normalize_task(task)

    @staticmethod
    def _normalize_task(item: dict[str, Any]) -> ManusTask:
        created_by_api_key = item.get("created_by_api_key") or {}
        return ManusTask(
            id=str(item.get("id", "")),
            status=str(item.get("status", "unknown")),
            created_at=int(item.get("created_at", 0) or 0),
            updated_at=int(item.get("updated_at", 0) or 0),
            title=str(item.get("title", "Untitled Manus task")),
            task_url=item.get("task_url"),
            credit_usage=item.get("credit_usage"),
            task_type=item.get("task_type"),
            created_by_api_key_name=created_by_api_key.get("name"),
        )
