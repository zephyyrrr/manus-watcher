from __future__ import annotations

import hashlib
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

    def list_messages(self, task_id: str) -> list[dict[str, Any]]:
        response = self.session.get(
            self._url("/v2/task.listMessages"),
            params={"task_id": task_id, "limit": 50, "order": "desc"},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        messages = payload.get("messages", [])
        return [item for item in messages if isinstance(item, dict)]

    def get_waiting_details(self, task_id: str) -> dict[str, Any]:
        messages = self.list_messages(task_id)
        waiting_description = ""
        waiting_for_event_type = ""
        assistant_message = ""
        assistant_signature = ""
        assistant_index = -1
        user_message = ""
        user_index = -1

        for index, item in enumerate(messages):
            status_update = item.get("status_update")
            if isinstance(status_update, dict) and str(status_update.get("agent_status", "")) == "waiting" and not waiting_description:
                status_detail = status_update.get("status_detail") or {}
                if isinstance(status_detail, dict):
                    waiting_description = str(status_detail.get("waiting_description", "") or "").strip()
                    waiting_for_event_type = str(status_detail.get("waiting_for_event_type", "") or "").strip()
                if not waiting_description:
                    waiting_description = str(status_update.get("description", "") or status_update.get("brief", "")).strip()

            if not assistant_message:
                assistant_payload = item.get("assistant_message")
                if isinstance(assistant_payload, dict):
                    assistant_message = str(assistant_payload.get("content", "") or "").strip()
                    if assistant_message:
                        assistant_signature = self._message_signature(item, assistant_payload, assistant_message, index)
                        assistant_index = index

            if not user_message:
                user_payload = item.get("user_message")
                if isinstance(user_payload, dict):
                    user_message = str(user_payload.get("content", "") or "").strip()
                    if user_message:
                        user_index = index

            if waiting_description and assistant_message and user_message:
                break

        combined_parts: list[str] = []
        for candidate in (waiting_description, assistant_message, user_message):
            if candidate and candidate not in combined_parts:
                combined_parts.append(candidate)

        return {
            "waiting_description": waiting_description,
            "waiting_for_event_type": waiting_for_event_type,
            "assistant_message": assistant_message,
            "assistant_signature": assistant_signature,
            "assistant_index": assistant_index,
            "user_message": user_message,
            "user_index": user_index,
            "combined_text": "\n\n".join(combined_parts).strip(),
        }

    @staticmethod
    def _message_signature(
        item: dict[str, Any],
        message_payload: dict[str, Any],
        message_text: str,
        index: int,
    ) -> str:
        for candidate in (
            item.get("id"),
            item.get("message_id"),
            message_payload.get("id"),
            message_payload.get("message_id"),
        ):
            if candidate:
                return str(candidate)

        created_at = message_payload.get("created_at") or item.get("created_at")
        if created_at:
            return f"assistant:{created_at}"

        digest = hashlib.sha256(message_text.encode("utf-8")).hexdigest()[:16]
        return f"assistant:{index}:{digest}"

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
