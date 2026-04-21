from __future__ import annotations

import argparse
import getpass
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from manus_watcher.config import DEFAULT_CONFIG_PATH, DEFAULT_PROMPT_DIR, ConfigError, load_config
from manus_watcher.providers.manus import ManusClient

LEGACY_REPLY_SUFFIXES = ("continue", "reply", "respond")
DOCUMENTED_SEND_MESSAGE_PATH = "/v2/task.sendMessage"
TASK_ID_PATTERN = re.compile(r"\*\*task_id\*\*: (.+)$", re.MULTILINE)
CLASSIFICATION_PATTERN = re.compile(r"\*\*classification\*\*: (.+)$", re.MULTILINE)
EVENT_TYPE_PATTERN = re.compile(r"Event type: \*\*(.+?)\*\*")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="manus-reply",
        description="List pending waiting tasks or send a reply to a waiting Manus task.",
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to the TOML configuration file.")
    parser.add_argument("--env-file", default=".env", help="Path to the optional environment file.")
    parser.add_argument("target", help="A Manus task ID to reply to, or 'list' to inspect pending waiting tasks.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--from-file", help="Read the reply message from a file.")
    group.add_argument("--message", help="Send a non-secret one-line reply directly on the command line.")
    return parser


def _extract(pattern: re.Pattern[str], text: str, default: str = "") -> str:
    match = pattern.search(text)
    if match is None:
        return default
    return match.group(1).strip()


def _first_heading(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return "Untitled waiting task"


def _resolve_prompt_directory(config_path: Path, env_path: Path) -> Path:
    try:
        config = load_config(config_path, env_path)
    except ConfigError:
        return DEFAULT_PROMPT_DIR
    return config.prompt_directory


def list_pending_waiting_tasks(prompt_directory: Path) -> int:
    prompt_directory.mkdir(parents=True, exist_ok=True)
    prompt_files = sorted(prompt_directory.glob("task_waiting-*.md"), key=lambda item: item.stat().st_mtime, reverse=True)
    if not prompt_files:
        print(f"No pending waiting-task prompts found in {prompt_directory}")
        return 0

    print(f"Pending waiting-task prompts in {prompt_directory}:")
    for prompt_file in prompt_files:
        text = prompt_file.read_text(encoding="utf-8")
        event_type = _extract(EVENT_TYPE_PATTERN, text, default="unknown")
        if event_type != "task_waiting":
            continue
        task_id = _extract(TASK_ID_PATTERN, text, default="unknown")
        classification = _extract(CLASSIFICATION_PATTERN, text, default="unclassified")
        title = _first_heading(text)
        updated = datetime.fromtimestamp(prompt_file.stat().st_mtime, tz=timezone.utc).isoformat()
        print(f"- task_id={task_id} | classification={classification} | updated={updated} | title={title}")
    return 0


def _build_legacy_payload(message_text: str) -> dict[str, Any]:
    return {"message": message_text}


def _build_documented_payload(task_id: str, message_text: str) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "message": {
            "content": [
                {
                    "type": "text",
                    "text": message_text,
                }
            ]
        },
    }


def _attempt_post(session: requests.Session, url: str, payload: dict[str, Any]) -> requests.Response:
    return session.post(url, json=payload, timeout=20)


def send_reply(task_id: str, message_text: str, client: ManusClient) -> tuple[str, dict[str, Any] | None, list[str]]:
    attempts: list[str] = []

    for suffix in LEGACY_REPLY_SUFFIXES:
        path = f"/tasks/{task_id}/{suffix}"
        response = _attempt_post(client.session, client._url(path), _build_legacy_payload(message_text))
        attempts.append(f"{path} -> {response.status_code}")
        if response.ok:
            payload = response.json() if response.content else None
            return path, payload, attempts
        if response.status_code in {401, 403}:
            response.raise_for_status()

    documented_path = DOCUMENTED_SEND_MESSAGE_PATH
    response = _attempt_post(client.session, client._url(documented_path), _build_documented_payload(task_id, message_text))
    attempts.append(f"{documented_path} -> {response.status_code}")
    response.raise_for_status()
    payload = response.json() if response.content else None
    return documented_path, payload, attempts


def _append_delivery_note(prompt_directory: Path, task_id: str, endpoint_path: str) -> None:
    prompt_directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(tz=timezone.utc).isoformat()
    for prompt_file in sorted(prompt_directory.glob("task_waiting-*.md")):
        text = prompt_file.read_text(encoding="utf-8")
        extracted_task_id = _extract(TASK_ID_PATTERN, text)
        if extracted_task_id != task_id:
            continue
        with prompt_file.open("a", encoding="utf-8") as handle:
            handle.write("\n## Reply Delivery\n\n")
            handle.write(f"- **timestamp**: {timestamp}\n")
            handle.write(f"- **endpoint_worked**: {endpoint_path}\n")
        break


def _prompt_for_secret_message() -> bytearray:
    secret_text = getpass.getpass("Reply message (hidden): ")
    try:
        return bytearray(secret_text.encode("utf-8"))
    finally:
        secret_text = ""


def _load_message_bytes(args: argparse.Namespace) -> tuple[bytearray, bool]:
    if args.from_file:
        file_path = Path(args.from_file).expanduser().resolve()
        return bytearray(file_path.read_text(encoding="utf-8").encode("utf-8")), False
    if args.message is not None:
        return bytearray(args.message.encode("utf-8")), False
    return _prompt_for_secret_message(), True


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    config_path = Path(args.config).expanduser().resolve()
    env_path = Path(args.env_file).expanduser().resolve()

    if args.target == "list":
        if args.from_file or args.message:
            parser.error("The 'list' command does not accept --from-file or --message.")
        prompt_directory = _resolve_prompt_directory(config_path, env_path)
        return list_pending_waiting_tasks(prompt_directory)

    try:
        config = load_config(config_path, env_path)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    message_bytes, used_hidden_prompt = _load_message_bytes(args)
    endpoint_path = ""
    try:
        client = ManusClient(config.manus)
        message_text = message_bytes.decode("utf-8")
        endpoint_path, payload, attempts = send_reply(args.target, message_text, client)
        _append_delivery_note(config.prompt_directory, args.target, endpoint_path)
        print(f"Reply sent for task {args.target} via {endpoint_path}")
        print("Attempt summary:")
        for attempt in attempts:
            print(f"- {attempt}")
        if payload:
            print(f"Response: {payload}")
        if used_hidden_prompt:
            print("The reply content was collected through hidden terminal input.")
        return 0
    except requests.HTTPError as exc:
        print(f"HTTP error while sending reply: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"Reply file not found: {exc}", file=sys.stderr)
        return 1
    finally:
        for index in range(len(message_bytes)):
            message_bytes[index] = 0
        message_bytes.clear()


if __name__ == "__main__":
    raise SystemExit(main())
