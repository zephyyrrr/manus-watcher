# Decommission log — legacy watcher infra

**Date:** 2026-04-22
**Branch:** `feat/autonomous-daemon`
**Commit:** chore(watcher): decommission legacy watchers and cron handoffs

## Removed

### OpenClaw cron jobs (deleted via `openclaw cron rm <id>`)
- `book-fix-watchdog` (1183372b-636d-411d-af0a-cb37f7135789)
- `book-fix-killswitch` (f9111095-b042-413b-87c4-a272abb991d7)
- `manus-watcher-bridge` (ee0a0a09-e6dd-4fd2-8d1c-94a777bb4eb3)
- `council-watchdog`, `council-watchdog-v2`, `council-killswitch` (removed prior)

### Filesystem artifacts
- `~/.manus-watcher/bridge-seen.json` — removed
- `C:\Users\jlear\.openclaw\workspace\tools\manus-watcher-bridge.ps1` — removed
- `~/.manus-watcher/prompts/DEPRECATED.md` — marker placed; no new writes after cutover

### Running processes
- Legacy `pythonw.exe` running old daemon — stopped

## Rationale

The previous architecture had three separate watcher loops:
1. manus-watcher daemon (pythonw, 30s poll) — wrote prompt files
2. manus-watcher-bridge cron (isolated Opus, 2min) — read prompt files, sent WhatsApp
3. book-fix-watchdog cron (isolated Opus, 10min) — polled Manus status, separate dedup

All three raced, missed transitions, and duplicated work. Replaced by a single autonomous daemon owning poll + auto-reply + completion + notification. See `docs/DESIGN-autonomous-daemon.md`.

## What survives
- `~/.manus-watcher/state.db` — kept temporarily for transition debugging; new daemon uses its own `state.json`. Can delete after new daemon stable for 48h.
- `~/.manus-watcher/logs/` — kept. New daemon logs here.
- Existing `manus-reply` CLI (reply.py) — retained and used by humans to unblock tasks when the daemon notifies `human-needed`.
