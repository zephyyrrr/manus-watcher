from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


DEFAULT_CONFIG_PATH = Path("config") / "manus-watcher.toml"
DEFAULT_STATE_PATH = Path.home() / ".manus-watcher" / "state.db"
DEFAULT_PROMPT_DIR = Path.home() / ".manus-watcher" / "prompts"
DEFAULT_LOG_DIR = Path.home() / ".manus-watcher" / "logs"


class ConfigError(RuntimeError):
    """Raised when configuration is invalid."""


@dataclass(slots=True)
class ManusConfig:
    api_key: str
    base_url: str = "https://api.manus.ai"
    poll_interval_seconds: int = 30
    recent_task_limit: int = 50
    scope: str = "standard"


@dataclass(slots=True)
class GitHubRepoConfig:
    owner: str
    name: str
    token: str
    branch_prefix: str = "manus/"
    branch_prefixes: tuple[str, ...] = field(default_factory=tuple)
    poll_interval_seconds: int = 30
    base_branch: str = "main"

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def watched_branch_prefixes(self) -> tuple[str, ...]:
        prefixes = [prefix.strip() for prefix in self.branch_prefixes if prefix.strip()]
        if not prefixes:
            prefixes = [self.branch_prefix.strip() or "manus/"]
        deduped: list[str] = []
        for prefix in prefixes:
            if prefix not in deduped:
                deduped.append(prefix)
        return tuple(deduped)


@dataclass(slots=True)
class NotificationConfig:
    open_browser_on_waiting: bool = True
    open_browser_on_branch_update: bool = False
    open_browser_on_error: bool = True
    windows_toast: bool = True


@dataclass(slots=True)
class WatcherConfig:
    manus: ManusConfig
    github_repositories: list[GitHubRepoConfig]
    notifications: NotificationConfig = field(default_factory=NotificationConfig)
    state_db_path: Path = DEFAULT_STATE_PATH
    prompt_directory: Path = DEFAULT_PROMPT_DIR
    log_directory: Path = DEFAULT_LOG_DIR


def expand_env_vars(value: Any) -> Any:
    if isinstance(value, str):
        return os.path.expandvars(value)
    if isinstance(value, list):
        return [expand_env_vars(item) for item in value]
    if isinstance(value, dict):
        return {key: expand_env_vars(item) for key, item in value.items()}
    return value


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _require_string(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"Expected a non-empty string for '{key}'.")
    return value


def _require_int(data: dict[str, Any], key: str, default: int) -> int:
    value = data.get(key, default)
    if not isinstance(value, int) or value <= 0:
        raise ConfigError(f"Expected a positive integer for '{key}'.")
    return value


def _normalize_branch_prefixes(repo: dict[str, Any]) -> tuple[str, ...]:
    branch_prefixes_raw = repo.get("branch_prefixes")
    if isinstance(branch_prefixes_raw, str):
        branch_prefixes = [branch_prefixes_raw]
    elif isinstance(branch_prefixes_raw, list):
        branch_prefixes = [item for item in branch_prefixes_raw if isinstance(item, str) and item.strip()]
    elif branch_prefixes_raw is None:
        branch_prefixes = []
    else:
        raise ConfigError("Expected 'branch_prefixes' to be a string or a list of strings.")

    branch_prefix = str(repo.get("branch_prefix", "manus/")).strip() or "manus/"
    if not branch_prefixes:
        branch_prefixes = [branch_prefix]
    return tuple(branch_prefixes)


def load_config(config_path: Path, env_path: Path | None = None) -> WatcherConfig:
    config_path = config_path.expanduser().resolve()
    if env_path is not None:
        load_env_file(env_path.expanduser().resolve())
    if not config_path.exists():
        raise ConfigError(f"Config file not found: {config_path}")

    with config_path.open("rb") as handle:
        raw = tomllib.load(handle)

    raw = expand_env_vars(raw)
    manus_raw = raw.get("manus")
    if not isinstance(manus_raw, dict):
        raise ConfigError("Missing [manus] configuration section.")

    github_raw = raw.get("github", {}).get("repositories")
    if not isinstance(github_raw, list) or not github_raw:
        raise ConfigError("At least one [[github.repositories]] entry is required.")

    manus = ManusConfig(
        api_key=_require_string(manus_raw, "api_key"),
        base_url=manus_raw.get("base_url", "https://api.manus.ai"),
        poll_interval_seconds=_require_int(manus_raw, "poll_interval_seconds", 30),
        recent_task_limit=_require_int(manus_raw, "recent_task_limit", 50),
        scope=manus_raw.get("scope", "standard"),
    )

    repositories: list[GitHubRepoConfig] = []
    for repo in github_raw:
        if not isinstance(repo, dict):
            raise ConfigError("Repository entries must be tables.")
        repositories.append(
            GitHubRepoConfig(
                owner=_require_string(repo, "owner"),
                name=_require_string(repo, "name"),
                token=_require_string(repo, "token"),
                branch_prefix=str(repo.get("branch_prefix", "manus/")).strip() or "manus/",
                branch_prefixes=_normalize_branch_prefixes(repo),
                poll_interval_seconds=_require_int(repo, "poll_interval_seconds", 30),
                base_branch=repo.get("base_branch", "main"),
            )
        )

    notifications_raw = raw.get("notifications", {})
    notifications = NotificationConfig(
        open_browser_on_waiting=bool(notifications_raw.get("open_browser_on_waiting", True)),
        open_browser_on_branch_update=bool(notifications_raw.get("open_browser_on_branch_update", False)),
        open_browser_on_error=bool(notifications_raw.get("open_browser_on_error", True)),
        windows_toast=bool(notifications_raw.get("windows_toast", True)),
    )

    state_db_path = Path(raw.get("paths", {}).get("state_db_path", str(DEFAULT_STATE_PATH))).expanduser()
    prompt_directory = Path(raw.get("paths", {}).get("prompt_directory", str(DEFAULT_PROMPT_DIR))).expanduser()
    log_directory = Path(raw.get("paths", {}).get("log_directory", str(DEFAULT_LOG_DIR))).expanduser()

    return WatcherConfig(
        manus=manus,
        github_repositories=repositories,
        notifications=notifications,
        state_db_path=state_db_path,
        prompt_directory=prompt_directory,
        log_directory=log_directory,
    )
