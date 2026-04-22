from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from manus_watcher.config import DEFAULT_CONFIG_PATH, ConfigError, load_config
from manus_watcher.daemon import AutonomousDaemon
from manus_watcher.notify import make_notifier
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
    parser = argparse.ArgumentParser(prog="manus-watcher", description="Autonomous Manus task daemon.")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to the TOML configuration file.")
    parser.add_argument("--env-file", default=".env", help="Path to the optional environment file.")
    parser.add_argument("--log-level", default="INFO", help="Logging level, such as INFO or DEBUG.")

    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("run", help="Run continuously as a local daemon.")
    subparsers.add_parser("run-once", help="Run one polling cycle and exit.")
    subparsers.add_parser("validate", help="Validate Manus and GitHub access.")
    subparsers.add_parser("init", help="Create sample config and env files in the current directory.")
    subparsers.add_parser("status", help="Live TUI display (claw-status).")
    subparsers.add_parser("web", help="Start localhost:7777 web status server.")
    cred_parser = subparsers.add_parser("credentials", help="Manage keyring credentials.")
    cred_sub = cred_parser.add_subparsers(dest="cred_command", required=True)
    add_p = cred_sub.add_parser("add", help="Add a credential to the keyring and map it in credentials.json.")
    add_p.add_argument("name", help="Logical credential name, e.g. github_pat")
    cred_sub.add_parser("list", help="List configured credential names.")

    nonce_parser = subparsers.add_parser("register-nonce", help="Associate a spawn-id nonce with a Manus task id.")
    nonce_parser.add_argument("task_id")
    nonce_parser.add_argument("nonce")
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


def _daemon(config_path: Path, env_path: Path) -> AutonomousDaemon:
    config = load_config(config_path, env_path)
    notifier = make_notifier()
    return AutonomousDaemon(config, notifier=notifier)


def run_once(config_path: Path, env_path: Path) -> int:
    daemon = _daemon(config_path, env_path)
    status = daemon.poll_once()
    print(f"Polling cycle complete. {len(status.get('tasks', {}))} task(s) in status.")
    return 0


def run_forever(config_path: Path, env_path: Path) -> int:
    daemon = _daemon(config_path, env_path)
    daemon.run_forever()
    return 0


def credentials_add(name: str) -> int:
    try:
        import keyring  # type: ignore
    except ImportError:
        print("keyring package not installed. Run: pip install keyring", file=sys.stderr)
        return 2
    import getpass as gp
    service = f"manus-watcher"
    value = gp.getpass(f"Enter secret for {name!r} (hidden): ")
    if not value.strip():
        print("empty, aborted.")
        return 1
    keyring.set_password(service, name, value)
    value = "\x00" * len(value)  # noqa: F841  (best-effort wipe)
    import json
    creds_path = Path.home() / ".manus-watcher" / "credentials.json"
    creds_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        existing = json.loads(creds_path.read_text(encoding="utf-8")) if creds_path.exists() else {}
    except Exception:
        existing = {}
    existing[name] = f"{service}:{name}"
    creds_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    print(f"Stored {name!r} in keyring and mapped in {creds_path}")
    return 0


def credentials_list() -> int:
    import json
    creds_path = Path.home() / ".manus-watcher" / "credentials.json"
    if not creds_path.exists():
        print("(no credentials configured)")
        return 0
    try:
        data = json.loads(creds_path.read_text(encoding="utf-8"))
    except Exception:
        print("credentials.json unreadable")
        return 1
    if not data:
        print("(no credentials configured)")
        return 0
    for k, v in data.items():
        print(f"{k}\t-> keyring ref: {v}")
    return 0


def register_nonce(task_id: str, nonce: str, config_path: Path, env_path: Path) -> int:
    daemon = _daemon(config_path, env_path)
    daemon.register_spawn_nonce(task_id, nonce)
    print(f"Registered nonce for task {task_id}")
    return 0


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    configure_logging(args.log_level)

    config_path = Path(args.config).expanduser().resolve()
    env_path = Path(args.env_file).expanduser().resolve()

    try:
        if args.command == "init":
            return init_files(config_path, env_path)
        if args.command == "validate":
            return validate_access(config_path, env_path)
        if args.command == "run-once":
            return run_once(config_path, env_path)
        if args.command == "run":
            return run_forever(config_path, env_path)
        if args.command == "status":
            from manus_watcher.tui import main as tui_main
            return tui_main()
        if args.command == "web":
            from manus_watcher.web import serve
            serve()
            return 0
        if args.command == "credentials":
            if args.cred_command == "add":
                return credentials_add(args.name)
            if args.cred_command == "list":
                return credentials_list()
        if args.command == "register-nonce":
            return register_nonce(args.task_id, args.nonce, config_path, env_path)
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
