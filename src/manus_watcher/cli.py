from __future__ import annotations

import argparse
import getpass
import logging
import sys
from pathlib import Path

from manus_watcher.config import DEFAULT_CONFIG_PATH, ConfigError, load_config
from manus_watcher.daemon import WatcherDaemon
from manus_watcher.providers.github import GitHubClient
from manus_watcher.providers.manus import ManusClient

SAMPLE_ENV = """# Copy this file to .env and fill in your secrets.
MANUS_API_KEY=
GITHUB_PAT=
"""

SAMPLE_CONFIG = """[manus]
api_key = \"${MANUS_API_KEY}\"
base_url = \"https://api.manus.ai\"
poll_interval_seconds = 30
recent_task_limit = 50
scope = \"standard\"

[notifications]
open_browser_on_waiting = true
open_browser_on_branch_update = false
open_browser_on_error = true
windows_toast = true

[paths]
state_db_path = \"~/.manus-watcher/state.db\"
prompt_directory = \"~/.manus-watcher/prompts\"
log_directory = \"~/.manus-watcher/logs\"

[[github.repositories]]
owner = \"a-programmers-programmer\"
name = \"manus-watcher\"
token = \"${GITHUB_PAT}\"
branch_prefix = \"manus/\"
poll_interval_seconds = 30
base_branch = \"main\"
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="manus-watcher", description="Watch Manus tasks and GitHub manus/* branches.")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to the TOML configuration file.")
    parser.add_argument("--env-file", default=".env", help="Path to the optional environment file.")
    parser.add_argument("--log-level", default="INFO", help="Logging level, such as INFO or DEBUG.")

    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("run", help="Run continuously as a local daemon.")
    subparsers.add_parser("run-once", help="Run one polling cycle and exit.")
    subparsers.add_parser("validate", help="Validate Manus and GitHub access.")
    subparsers.add_parser("init", help="Create sample config and env files in the current directory.")
    return parser


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def init_files(config_path: Path, env_path: Path) -> int:
    if not env_path.exists():
        env_path.write_text(SAMPLE_ENV, encoding="utf-8")
    if not config_path.exists():
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(SAMPLE_CONFIG, encoding="utf-8")
    print(f"Initialized {config_path} and {env_path}")
    return 0


def validate_access(config_path: Path, env_path: Path) -> int:
    config = load_config(config_path, env_path)
    manus_client = ManusClient(config.manus)
    tasks = manus_client.list_tasks()
    print(f"Manus access OK. Retrieved {len(tasks)} task(s).")
    for repo in config.github_repositories:
        client = GitHubClient(repo)
        payload = client.validate_repository_access()
        print(f"GitHub access OK for {payload.get('full_name')}")
    return 0


def run_once(config_path: Path, env_path: Path) -> int:
    config = load_config(config_path, env_path)
    daemon = WatcherDaemon(config)
    try:
        events = daemon.poll_once()
    finally:
        daemon.close()
    print(f"Polling cycle complete. Emitted {len(events)} event(s).")
    for event in events:
        print(f"- {event.event_type}: {event.title}")
    return 0


def run_forever(config_path: Path, env_path: Path) -> int:
    config = load_config(config_path, env_path)
    daemon = WatcherDaemon(config)
    try:
        daemon.run_forever()
    finally:
        daemon.close()
    return 0


def prompt_for_pat_if_needed() -> None:
    if not sys.stdin.isatty():
        return
    if Path(".env").exists():
        return
    answer = input("Create a local .env template now? [Y/n] ").strip().lower()
    if answer in {"", "y", "yes"}:
        Path(".env").write_text(SAMPLE_ENV, encoding="utf-8")
        print("A local .env template has been created. You should enter your PAT and Manus API key before validation.")


def maybe_prompt_for_git_pat() -> None:
    if not sys.stdin.isatty():
        return
    if "GITHUB_PAT" in sys.argv or "--env-file" in sys.argv:
        return
    _ = getpass.getpass("If you need a GitHub PAT for local validation, enter it in .env instead of pasting it into shell history. Press Enter to continue. ")


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    configure_logging(args.log_level)

    config_path = Path(args.config).expanduser().resolve()
    env_path = Path(args.env_file).expanduser().resolve()

    try:
        if args.command == "init":
            prompt_for_pat_if_needed()
            return init_files(config_path, env_path)
        if args.command == "validate":
            maybe_prompt_for_git_pat()
            return validate_access(config_path, env_path)
        if args.command == "run-once":
            return run_once(config_path, env_path)
        if args.command == "run":
            return run_forever(config_path, env_path)
        parser.print_help()
        return 1
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
