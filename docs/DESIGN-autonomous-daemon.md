# manus-watcher — autonomous daemon redesign

**Status:** DRAFT — awaiting approval
**Author:** Jarvis
**Date:** 2026-04-22
**Target repo:** https://github.com/zephyyrrr/manus-watcher (branch: `feat/autonomous-daemon`)
**Goal:** Single autonomous daemon. One status file. Three read surfaces. Zero multi-writer races.

---

## 1. Finalized `status.json` schema

Canonical shape. Daemon is sole writer. Atomic write (temp → rename). One file at `%USERPROFILE%\.manus-watcher\status.json`.

```json
{
  "daemon": {
    "pid": 50300,
    "started_at": "2026-04-22T07:30:00Z",
    "last_poll_at": "2026-04-22T07:45:30Z",
    "poll_count": 1247,
    "version": "a3f9c2e",
    "next_poll_at": "2026-04-22T07:46:00Z"
  },
  "tasks": {
    "<task_id>": {
      "title": "string",
      "status": "running|stopped|completed|failed|unknown",
      "is_ours": true,
      "spawn_nonce": "hex16",
      "manus_last_message_preview": "first 200 chars of latest assistant text",
      "manus_last_message_hash": "sha256:16",
      "claw_last_action": "<EventAction>",
      "claw_last_action_at": "2026-04-22T07:45:12Z",
      "claw_next_expected": "polling_for_completion|awaiting_human|idle",
      "auto_replies_sent": 1,
      "requires_human": false,
      "current_handler": null
    }
  },
  "recent_events": [
    {
      "ts": "2026-04-22T07:45:12Z",
      "task_id": "<task_id>",
      "level": "info|warn|error",
      "event": "<EventAction>",
      "details": "free-text, truncated to 500 chars"
    }
  ],
  "rate_limits": {
    "auto_replies_last_hour": 4,
    "auto_replies_hour_window_start": "2026-04-22T06:45:00Z"
  }
}
```

`current_handler` when non-null:
```json
{
  "name": "render-and-score",
  "pid": 12345,
  "phase": "<HandlerPhase>",
  "started_at": "2026-04-22T07:44:05Z",
  "progress_pct": 40,
  "last_event_at": "2026-04-22T07:45:10Z"
}
```

## 2. Event and phase taxonomy (fixed sets)

### `claw_last_action` / event names (EventAction)
- `idle` — no work this cycle
- `detected_stall` — task entered running-with-blocking-message
- `detected_credential_ask` — block classified as credential
- `detected_content_ask` — block classified as non-credential question
- `auto_replied` — daemon posted credential back successfully
- `rate_limited` — would have auto-replied but gate failed; human notified
- `notified_human` — sent WhatsApp alert (completion, error, or human-needed)
- `handler_started`
- `handler_progress`
- `handler_completed`
- `handler_failed`
- `integrated` — post-handler: pulled branch, ran build + render + score
- `daemon_recovery` — daemon started after being down >120s

### `HandlerPhase`
- `queued`
- `cloning`
- `syncing_ue5`
- `building_msvc`
- `rendering`
- `scoring`
- `alerting`
- `done`

### `level`
- `info`
- `warn`
- `error`

## 3. Atomic write strategy

**Problem:** Windows rename-over-existing can EPERM if AV or reader has open handle.

**Strategy:**
1. Daemon writes `status.json.tmp` (same directory).
2. `os.replace(tmp, status.json)` — atomic on NTFS when same volume.
3. On EPERM (seen previously in OpenClaw logs), retry with 50ms backoff up to 5× before logging warning and proceeding (next cycle will overwrite). **Do NOT crash the daemon on atomic-write failure** — readers will just see slightly stale JSON for one cycle.
4. Readers (`claw-status`, web, bridge) always open-read-close quickly. Never hold the file handle across sleeps.
5. Schema version embedded as `daemon.version` so readers can detect and skip incompatible cycles during rolling upgrades.

## 4. Events log (handler → daemon channel)

**Path:** `%USERPROFILE%\.manus-watcher\events.log` (append-only JSONL)

- Handlers ONLY append. Never truncate.
- Daemon tails last N (default 200) lines each poll cycle, merges most recent 50 into `status.recent_events`.
- Log rotates daily (`events-YYYY-MM-DD.log`) at midnight UTC; tail logic handles cross-file lookup for last N.
- Never blocks on write (open in append mode, fsync only on handler `handler_completed`/`handler_failed`).

## 5. Auto-reply gates (all 5 must pass)

1. **Ours:** `spawn-id:<nonce>` appears in the task's first user message. Nonce generated client-side on spawn, stored in `state.json` under `spawn_nonces[task_id] = nonce`.
2. **Per-task limit:** `auto_replies_sent[task_id] < 3`.
3. **Global limit:** `rate_limits.auto_replies_last_hour < 10` (sliding hour window).
4. **Credential mapped:** `~/.manus-watcher/credentials.json` contains a keyring ref for the requested credential name (e.g., `github_pat` → keyring entry `manus-watcher:github_pat`).
5. **Keyring-read at send time:** Use `keyring` package (Windows Credential Manager backend). Read value → send → `del value` immediately. Never write plaintext to disk, never log the value.

**Permanent poisoning:** If per-task count hits 3, task marked `requires_human: true` forever; no future auto-replies regardless of counter rotation.

## 6. WhatsApp notification rules

Replace current bridge cron's "any new waiting" with narrow triggers:

- `completion + ours` → "Task {id} completed ({title}), handler {name} started"
- `completion + not-ours` → "Task {id} completed (not-ours): {title}"
- `human-needed` → "Manus task {id} needs you: {preview}\nRun: manus-reply {id}"
- `daemon-down-recovery` → "manus-watcher recovered after {downtime}s outage"
- `handler_failed` → "Handler {name} for {id} failed: {details}"

NOT sent:
- Auto-replied credential asks (silent when gates pass)
- Handler progress events (visible via TUI/web)
- Periodic heartbeats

## 7. Decommission checklist

Before shipping the new daemon, DELETE these:

| Item | Where | Command |
|---|---|---|
| `book-fix-watchdog` cron | OpenClaw cron | `openclaw cron rm 1183372b-636d-411d-af0a-cb37f7135789` |
| `book-fix-killswitch` cron | OpenClaw cron | `openclaw cron rm f9111095-b042-413b-87c4-a272abb991d7` |
| `manus-watcher-bridge` cron | OpenClaw cron | `openclaw cron rm ee0a0a09-e6dd-4fd2-8d1c-94a777bb4eb3` |
| Old `bridge-seen.json` dedup file | `~/.manus-watcher/bridge-seen.json` | `del` |
| Old prompt-file handoff | `~/.manus-watcher/prompts/` | keep directory, mark `prompts/DEPRECATED.txt`; no process writes/reads it after cutover |
| `scripts/manus-watcher-bridge.ps1` | workspace tools dir | `del` |
| Old running daemon (pythonw PID) | process | `Stop-Process -Name pythonw` before install |

Current state captured: all tasks presumed resolved or need manual check post-cutover.

## 8. Read surfaces (all consume status.json)

### `claw-status` TUI
- `rich.Live` refresh every 1s
- 3-panel layout: daemon health strip (top 3 lines), active-tasks table (middle), recent-events panel (bottom 8 lines)
- Green/yellow/red for daemon poll age (<60s / <300s / >300s)
- Exit: Ctrl+C

### Web surface `http://127.0.0.1:7777`
- stdlib `http.server` + SSE
- Binds loopback only; no auth (localhost-only is the auth)
- Serves HTML shell + `/stream` SSE endpoint re-reading status.json every 1s
- Pre-formatted JSON dump for now; can upgrade to structured widgets later

### WhatsApp (new bridge rules)
- Replaces current bridge cron. Stays as a cron? NO — moves into daemon itself. Single process.
- When daemon emits event matching one of the 6 WhatsApp triggers above, call the OpenClaw `message` tool via openclaw CLI or direct HTTP to gateway.
- Dedup via last-sent-hash in state; identical message within 5min is suppressed.

## 9. Cutover plan

Two separate commits:
1. **`chore(watcher): decommission legacy watchers and cron handoffs`** — deletes cron jobs, old bridge script, old prompt-writing code paths in daemon. Leaves old `~/.manus-watcher/prompts/` directory alone for archival.
2. **`feat(watcher): autonomous daemon with status.json + TUI + web`** — adds new modules: `daemon.py` (replaced), `tui.py`, `web.py`, `status_writer.py`, `auto_reply.py`, `events.py`. Adds tests per §10.

Feature branch: `feat/autonomous-daemon` off main.

## 10. Test plan (must pass before declaring done)

| # | Test | Expected |
|---|---|---|
| a | Spawn a mock task with `spawn-id:<nonce>` in prompt, mock `fetch_task_detail` to return PAT ask | Daemon reads keyring, calls `continue`, `status.tasks[id].claw_last_action = "auto_replied"`, `auto_replies_sent = 1`, NO WhatsApp sent |
| b | Mock task transitions `running → completed`, spawn handler | TUI shows `handler_started` within 2s, phases progress to `done`, final `handler_completed` event |
| c | Kill daemon mid-cycle, restart | No double-auto-reply (state persists `auto_replies_sent`), completion still detected (status cache + scan |
| d | 4th credential ask on same task | `requires_human: true`, `claw_last_action = "rate_limited"`, WhatsApp sent once |
| e | Auto-handled credential ask | WhatsApp silent — verify no message tool invocation |
| f | Daemon-down-recovery: simulate 150s gap in `last_poll_at` then resume | On restart emits `daemon_recovery` event + WhatsApp |
| g | Atomic-write EPERM retry: force a file handle held on status.json during write | No crash; status updates eventually |
| h | Events log rotation at midnight UTC | Daemon still reads last 200 lines across old+new file |

## 11. What this does NOT do (out of scope, future passes)

- No auto-approval of content questions (those still notify human; Claude draft workflow can come back later).
- No auto-restart-on-crash of daemon (use Windows Task Scheduler for that separately).
- No encrypted state file (keyring handles secrets; state is structural only).
- No multi-user support.

---

**Awaiting approval.** If yes → implement in the order §9 prescribes. If changes wanted → note them, I'll revise and re-post.
