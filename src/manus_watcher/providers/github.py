from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import requests

from manus_watcher.config import GitHubRepoConfig
from manus_watcher.models import GitHubBranch


class GitHubClient:
    def __init__(self, config: GitHubRepoConfig, session: requests.Session | None = None) -> None:
        self.config = config
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {config.token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "manus-watcher/0.1.0",
            }
        )

    def list_manus_branches(self) -> list[GitHubBranch]:
        url = f"https://api.github.com/repos/{self.config.owner}/{self.config.name}/branches"
        response = self.session.get(url, params={"per_page": 100}, timeout=20)
        response.raise_for_status()
        items = response.json()
        branches: list[GitHubBranch] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            branch_name = str(item.get("name", ""))
            if not any(branch_name.startswith(prefix) for prefix in self.config.watched_branch_prefixes):
                continue
            sha = str(((item.get("commit") or {}).get("sha")) or "")
            compare_url = self.compare_url(branch_name)
            branches.append(
                GitHubBranch(
                    repository_full_name=self.config.full_name,
                    name=branch_name,
                    sha=sha,
                    html_url=f"https://github.com/{self.config.full_name}/tree/{branch_name}",
                    compare_url=compare_url,
                    updated_at=datetime.now(tz=timezone.utc),
                )
            )
        return branches

    def compare_url(self, branch_name: str) -> str:
        return f"https://github.com/{self.config.full_name}/compare/{self.config.base_branch}...{branch_name}"

    def validate_repository_access(self) -> dict[str, Any]:
        url = f"https://api.github.com/repos/{self.config.owner}/{self.config.name}"
        response = self.session.get(url, timeout=20)
        response.raise_for_status()
        return response.json()
