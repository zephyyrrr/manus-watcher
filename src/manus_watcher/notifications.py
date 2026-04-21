from __future__ import annotations

import platform
import re
import shutil
import subprocess
import tempfile
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

from manus_watcher.config import GitHubRepoConfig
from manus_watcher.models import WatchEvent


class NotificationDispatcher:
    def __init__(
        self,
        prompt_directory: Path,
        windows_toast: bool = True,
        primary_repo: GitHubRepoConfig | None = None,
    ) -> None:
        self.prompt_directory = prompt_directory
        self.prompt_directory.mkdir(parents=True, exist_ok=True)
        self.windows_toast = windows_toast
        self.primary_repo = primary_repo

    def emit(self, event: WatchEvent, open_in_browser: bool = False) -> None:
        prompt_path = self._write_prompt_file(event)
        event.metadata["prompt_path"] = str(prompt_path)
        self._prepare_artifacts(event, prompt_path)

        delivered = False
        if self.windows_toast and platform.system() == "Windows":
            delivered = self._emit_windows_toast(event)
        if not delivered:
            self._emit_console(event)
        if open_in_browser and event.action_url:
            webbrowser.open(event.action_url)

    def _prepare_artifacts(self, event: WatchEvent, prompt_path: Path) -> None:
        if event.event_type == "task_waiting" and event.metadata.get("classification") == "content-question":
            draft = self._draft_waiting_reply(event)
            self._append_section(prompt_path, "Claude Draft", draft)
            event.metadata["draft_path"] = str(prompt_path)
        elif event.event_type == "branch_updated":
            review_text = self._review_branch(event)
            review_path = self._write_branch_review_file(event, review_text)
            event.metadata["review_path"] = str(review_path)
            self._append_section(prompt_path, "Automated Review", f"Saved branch review to `{review_path}`.")

    def _write_branch_review_file(self, event: WatchEvent, review_text: str) -> Path:
        branch = event.branch
        branch_fragment = self._safe_fragment(branch.name if branch else "branch")
        repository_fragment = self._safe_fragment(branch.repository_full_name if branch else "repository")
        sha_fragment = (branch.sha[:12] if branch and branch.sha else "unknownsha")
        output_path = self.prompt_directory / f"branch-review-{repository_fragment}-{branch_fragment}-{sha_fragment}.md"
        lines = [
            f"# Branch Review: {branch.repository_full_name if branch else 'Unknown repository'} {branch.name if branch else ''}".strip(),
            "",
            f"- **repository**: {branch.repository_full_name if branch else 'N/A'}",
            f"- **branch**: {branch.name if branch else 'N/A'}",
            f"- **sha**: {branch.sha if branch else 'N/A'}",
            f"- **compare_url**: {branch.compare_url if branch and branch.compare_url else 'N/A'}",
            "",
            review_text,
            "",
        ]
        output_path.write_text("\n".join(lines), encoding="utf-8")
        return output_path

    def _emit_windows_toast(self, event: WatchEvent) -> bool:
        executable = shutil.which("powershell") or shutil.which("pwsh")
        if executable is None:
            return False
        title = event.title.replace("'", "''")
        body = self._toast_body(event).replace("'", "''")
        command = (
            "Import-Module BurntToast -ErrorAction SilentlyContinue; "
            f"New-BurntToastNotification -Text '{title}', '{body}'"
        )
        result = subprocess.run(
            [executable, "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        return result.returncode == 0

    def _emit_console(self, event: WatchEvent) -> None:
        print(f"[{event.severity.upper()}] {event.title}\n{self._toast_body(event)}\n")

    def _write_prompt_file(self, event: WatchEvent) -> Path:
        file_name = f"{event.event_type}-{event.dedupe_key.replace(':', '_')}.md"
        output_path = self.prompt_directory / file_name
        metadata_lines = []
        excluded_metadata = {"waiting_message", "prompt_path", "review_path", "draft_path"}
        for key, value in sorted(event.metadata.items()):
            if key in excluded_metadata or value in {"", None}:
                continue
            metadata_lines.append(f"- **{key}**: {value}")
        metadata_block = "\n".join(metadata_lines) if metadata_lines else "No extra metadata was recorded."
        waiting_message = str(event.metadata.get("waiting_message", "") or "").strip()
        lines = [
            f"# {event.title}",
            "",
            event.body,
            "",
            f"Severity: **{event.severity}**",
            f"Event type: **{event.event_type}**",
            f"Action URL: **{event.action_url or 'N/A'}**",
            "",
            "## Metadata",
            "",
            metadata_block,
            "",
        ]
        if waiting_message:
            lines.extend([
                "## Waiting Message",
                "",
                waiting_message,
                "",
            ])
        output_path.write_text("\n".join(lines), encoding="utf-8")
        return output_path

    def _toast_body(self, event: WatchEvent) -> str:
        if event.event_type == "task_waiting":
            classification = str(event.metadata.get("classification", "")).strip()
            task_id = str(event.metadata.get("task_id", "")).strip()
            prompt_path = event.metadata.get("prompt_path")
            if classification == "credential-needed":
                return f"Run manus-reply {task_id} to answer with hidden input. Review the prompt file separately if needed."
            if prompt_path:
                return f"A draft response is ready in {Path(str(prompt_path)).name}. Review it before sending."
            return "A content reply draft is ready for review."

        if event.event_type == "branch_updated" and event.metadata.get("review_path"):
            return f"Saved automated review to {Path(str(event.metadata['review_path'])).name}."

        return event.body

    def _append_section(self, path: Path, heading: str, body: str) -> None:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"## {heading}\n\n{body.strip()}\n\n")

    def _draft_waiting_reply(self, event: WatchEvent) -> str:
        waiting_message = str(event.metadata.get("waiting_message", "") or "").strip()
        task_id = str(event.metadata.get("task_id", "") or "").strip()
        task_title = event.task.title if event.task else "Untitled Manus task"
        prompt = (
            "Draft a concise response for a waiting Manus task. "
            "Use the repository context available in the current working tree. "
            "Do not fabricate credentials, secrets, or external facts. "
            "If the repository context is insufficient, say so briefly.\n\n"
            f"Task ID: {task_id}\n"
            f"Task Title: {task_title}\n\n"
            "Waiting message:\n"
            f"{waiting_message}\n\n"
            "Return only the draft reply text that the user could send back to Manus."
        )
        return self._run_claude_with_repo(prompt, fallback_heading="Claude Draft Unavailable")

    def _review_branch(self, event: WatchEvent) -> str:
        branch = event.branch
        if branch is None:
            return "Claude review was skipped because branch metadata was unavailable."
        base_branch = self.primary_repo.base_branch if self.primary_repo else "main"
        prompt = (
            "Review the changes in this repository for the watched branch below. "
            "Focus on correctness issues, regressions, missing tests, security concerns, and release risks. "
            "Prefer concrete findings tied to files or behaviors. If no material issues are found, say so clearly.\n\n"
            f"Repository: {branch.repository_full_name}\n"
            f"Base branch: {base_branch}\n"
            f"Review branch: {branch.name}\n"
            f"Branch sha: {branch.sha}\n"
            f"Compare URL: {branch.compare_url or 'N/A'}\n\n"
            f"Use git diff {base_branch}...origin/{branch.name} if needed."
        )
        return self._run_claude_with_repo(
            prompt,
            branch_name=branch.name,
            fallback_heading="Claude Review Unavailable",
        )

    def _run_claude_with_repo(self, prompt: str, branch_name: str | None = None, fallback_heading: str = "Claude Unavailable") -> str:
        if self.primary_repo is None:
            return f"{fallback_heading}: no repository configuration was available."
        claude_path = shutil.which("claude")
        if claude_path is None:
            return f"{fallback_heading}: the claude command was not found on this system."

        temp_root = Path(tempfile.mkdtemp(prefix="manus-watcher-claude-"))
        repo_dir = temp_root / "repo"
        try:
            clone_result = subprocess.run(
                [
                    "git",
                    "clone",
                    "--depth",
                    "50",
                    "--branch",
                    self.primary_repo.base_branch,
                    self._repo_clone_url(self.primary_repo),
                    str(repo_dir),
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if clone_result.returncode != 0:
                return f"{fallback_heading}: repository clone failed: {clone_result.stderr.strip() or clone_result.stdout.strip() or 'unknown git error'}"

            if branch_name:
                fetch_result = subprocess.run(
                    ["git", "fetch", "origin", f"{branch_name}:refs/remotes/origin/{branch_name}", "--depth", "50"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    timeout=120,
                    check=False,
                )
                if fetch_result.returncode != 0:
                    return f"{fallback_heading}: branch fetch failed: {fetch_result.stderr.strip() or fetch_result.stdout.strip() or 'unknown git error'}"

            result = subprocess.run(
                [claude_path, "-p", prompt],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
            output = result.stdout.strip()
            if result.returncode != 0 or not output:
                stderr = result.stderr.strip() or result.stdout.strip() or "no output"
                return f"{fallback_heading}: {stderr}"
            return output
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)

    @staticmethod
    def _repo_clone_url(repo: GitHubRepoConfig) -> str:
        return f"https://{repo.token}@github.com/{repo.owner}/{repo.name}.git"

    @staticmethod
    def _safe_fragment(value: str) -> str:
        fragment = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip())
        return fragment.strip("-") or "item"
