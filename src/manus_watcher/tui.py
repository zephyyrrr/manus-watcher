"""claw-status — live TUI reading status.json."""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    from rich.console import Console
    from rich.live import Live
    from rich.table import Table
    from rich.panel import Panel
    from rich.layout import Layout
    from rich.text import Text
except ImportError:
    print("rich not installed. pip install rich", file=sys.stderr)
    sys.exit(2)

from manus_watcher.daemon import DEFAULT_STATUS_FILE


def age_s(iso: str) -> float:
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds()
    except Exception:
        return 9999


def health_text(daemon: dict) -> Text:
    age = age_s(daemon.get("last_poll_at", ""))
    pid = daemon.get("pid", "?")
    polls = daemon.get("poll_count", 0)
    version = daemon.get("version", "?")
    if age < 60:
        t = Text(f"● ALIVE  last poll {age:.0f}s ago  polls={polls}  pid={pid}  v={version}", style="bold green")
    elif age < 300:
        t = Text(f"● STALE  last poll {age:.0f}s ago  pid={pid}", style="bold yellow")
    else:
        t = Text(f"● DOWN   last poll {age:.0f}s ago  pid={pid}", style="bold red")
    return t


def build_tasks_panel(tasks: dict) -> Panel:
    if not tasks:
        return Panel(Text("(no active Manus tasks)", style="dim"), title="Active tasks", border_style="dim")
    tbl = Table(expand=True, show_lines=False)
    tbl.add_column("Task", max_width=20, overflow="ellipsis")
    tbl.add_column("Title", max_width=28, overflow="ellipsis")
    tbl.add_column("Status", max_width=10)
    tbl.add_column("Claw action", max_width=22)
    tbl.add_column("Next expected", max_width=18)
    tbl.add_column("Auto", justify="right", max_width=5)
    tbl.add_column("Preview", overflow="ellipsis")
    for tid, t in tasks.items():
        status_style = {
            "running": "cyan",
            "waiting": "yellow",
            "stopped": "green",
            "completed": "green",
            "error": "red",
        }.get(t.get("status", ""), "white")
        ours = "🟢" if t.get("is_ours") else "⚪"
        req_human = " ⚠" if t.get("requires_human") else ""
        tbl.add_row(
            f"{ours} {tid[:16]}",
            t.get("title", "")[:28],
            Text(t.get("status", ""), style=status_style),
            t.get("claw_last_action", "") + req_human,
            t.get("claw_next_expected", ""),
            str(t.get("auto_replies_sent", 0)) + "/3",
            t.get("manus_last_message_preview", "")[:80],
        )
    return Panel(tbl, title="Active tasks", border_style="blue")


def build_events_panel(events: list[dict]) -> Panel:
    tbl = Table(expand=True, show_header=False)
    tbl.add_column(max_width=10)
    tbl.add_column(max_width=22)
    tbl.add_column(max_width=20)
    tbl.add_column(overflow="ellipsis")
    level_color = {"info": "cyan", "warn": "yellow", "error": "red"}
    recent = events[-10:] if events else []
    for e in recent:
        ts = e.get("ts", "")[-8:]
        lvl = e.get("level", "info")
        ev = e.get("event", "")
        tid = e.get("task_id", "") or "·"
        details = e.get("details", "")
        tbl.add_row(ts, Text(ev, style=level_color.get(lvl, "white")), tid[:20], details[:100])
    return Panel(tbl, title="Recent events (last 10)", border_style="dim")


def build_rate_panel(rate_limits: dict) -> Panel:
    last_hour = rate_limits.get("auto_replies_last_hour", 0)
    color = "green" if last_hour < 5 else "yellow" if last_hour < 10 else "red"
    return Panel(Text(f"Auto-replies in last hour: {last_hour}/10", style=color), title="Rate limits", border_style="dim")


def render(status: dict) -> Layout:
    layout = Layout()
    layout.split_column(
        Layout(Panel(health_text(status.get("daemon", {})), border_style="bold"), size=3),
        Layout(name="tasks"),
        Layout(name="bottom", size=14),
    )
    layout["bottom"].split_row(
        Layout(build_events_panel(status.get("recent_events", [])), name="events"),
        Layout(build_rate_panel(status.get("rate_limits", {})), name="rate", size=40),
    )
    layout["tasks"].update(build_tasks_panel(status.get("tasks", {})))
    return layout


def main() -> int:
    console = Console()
    status_path = Path(DEFAULT_STATUS_FILE)
    console.print(f"[dim]Reading {status_path}...[/dim]")
    with Live(console=console, refresh_per_second=1, screen=True) as live:
        while True:
            try:
                raw = status_path.read_text(encoding="utf-8")
                status = json.loads(raw)
                live.update(render(status))
            except FileNotFoundError:
                live.update(Panel(Text(f"Waiting for {status_path} ...", style="dim")))
            except json.JSONDecodeError:
                # mid-write, skip this tick
                pass
            except Exception as exc:
                live.update(Panel(Text(f"Error: {exc}", style="red")))
            try:
                time.sleep(1)
            except KeyboardInterrupt:
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
