from __future__ import annotations

import platform
import shutil
import subprocess
import webbrowser
from pathlib import Path

from manus_watcher.models import WatchEvent


class NotificationDispatcher:
    def __init__(self, prompt_directory: Path, windows_toast: bool = True) -> None:
        self.prompt_directory = prompt_directory
        self.prompt_directory.mkdir(parents=True, exist_ok=True)
        self.windows_toast = windows_toast

    def emit(self, event: WatchEvent, open_in_browser: bool = False) -> None:
        self._write_prompt_file(event)
        delivered = False
        if self.windows_toast and platform.system() == "Windows":
            delivered = self._emit_windows_toast(event)
        if not delivered:
            self._emit_console(event)
        if open_in_browser and event.action_url:
            webbrowser.open(event.action_url)

    def _emit_windows_toast(self, event: WatchEvent) -> bool:
        executable = shutil.which("powershell") or shutil.which("pwsh")
        if executable is None:
            return False
        title = event.title.replace("'", "''")
        body = event.body.replace("'", "''")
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
        print(f"[{event.severity.upper()}] {event.title}\n{event.body}\n")

    def _write_prompt_file(self, event: WatchEvent) -> None:
        file_name = f"{event.event_type}-{event.dedupe_key.replace(':', '_')}.md"
        output_path = self.prompt_directory / file_name
        metadata_lines = [f"- **{key}**: {value}" for key, value in sorted(event.metadata.items())]
        metadata_block = "\n".join(metadata_lines) if metadata_lines else "No extra metadata was recorded."
        output_path.write_text(
            "\n".join(
                [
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
            ),
            encoding="utf-8",
        )
