# manus-watcher

**manus-watcher** is a Windows-first local daemon that watches two independent signals at the same time: Manus task state and GitHub `manus/*` branch movement. The goal is to eliminate the two failure modes in your current workflow. If Manus finishes work and pushes code to GitHub while a cron job misses the event, the daemon still sees the branch head change. If Manus pauses in a `waiting` state for credentials or confirmation, the daemon surfaces that stall locally with a toast notification and a prompt file instead of letting the task hang silently. The implementation is fully local and relies on polling rather than webhooks, tunnels, or third-party relay services. Manus exposes pollable task status through `task.list` and `task.detail`, including `running`, `waiting`, `stopped`, and `error` states.[1] [2] GitHub exposes branch head SHAs through the branches REST API, which is sufficient to detect `manus/*` updates.[3] Windows toast notifications are delivered through the BurntToast PowerShell command `New-BurntToastNotification`.[4]

| Capability | What manus-watcher does locally |
|---|---|
| Task stall detection | Polls Manus and raises an urgent local signal when a task enters `waiting` |
| Completion detection | Detects Manus tasks transitioning to `stopped` and GitHub `manus/*` branches changing SHA |
| Error detection | Raises a local signal when a task enters `error` |
| Missed-event recovery | Persists prior SHAs and task states in SQLite so a later polling cycle can still detect a missed update |
| Credential workflow | Creates a local prompt artifact and opens the task page when a waiting task likely needs a PAT, API key, or confirmation |
| Windows integration | Uses PowerShell toast notifications and includes Task Scheduler helpers |

## Architecture

The daemon is intentionally simple. A single Python process polls Manus and GitHub on a short interval, normalizes both APIs into local models, stores the last-seen task statuses and branch SHAs in SQLite, and emits deduplicated events. This avoids dependence on external infrastructure while still being robust to missed polling windows and restarts. Because there is no guaranteed first-party task-to-branch mapping in the documented task metadata, correlation is heuristic and layered. The daemon observes task titles, timestamps, task identifiers, and branch names, and it still provides value even when exact correlation is unavailable because branch advancement alone is a useful completion signal.

| Component | Responsibility |
|---|---|
| `manus_watcher.providers.manus` | Polls `task.list` and `task.detail` |
| `manus_watcher.providers.github` | Polls GitHub branch heads for `manus/*` |
| `manus_watcher.state_store` | Persists deduplication state in SQLite |
| `manus_watcher.correlator` | Heuristically matches tasks to branches |
| `manus_watcher.notifications` | Sends Windows toast notifications and fallback console output |
| `manus_watcher.cli` | Initializes config, validates access, runs once, or runs continuously |

## Repository layout

| Path | Purpose |
|---|---|
| `src/manus_watcher/` | Application source code |
| `tests/test_core.py` | Unit tests for correlation and deduplication |
| `config.example.toml` | Sample watcher configuration |
| `.env.example` | Sample local secrets file |
| `scripts/install_windows.ps1` | Windows installer and BurntToast bootstrap |
| `scripts/run_windows.ps1` | Windows launcher |
| `scripts/register_task_scheduler.ps1` | Windows Task Scheduler registration helper |
| `ARCHITECTURE.md` | Design notes for the local-only polling approach |

## Windows 11 setup

On the target machine, create the repository in `C:\Users\jlear\dev\manus-watcher`, then run the installer. The installer creates a virtual environment, installs the package in editable mode, installs BurntToast for the current user if needed, and copies the sample `.env` and configuration files into place.

```powershell
Set-Location "C:\Users\jlear\dev\manus-watcher"
PowerShell -ExecutionPolicy Bypass -File "C:\Users\jlear\dev\manus-watcher\scripts\install_windows.ps1" -ProjectRoot "C:\Users\jlear\dev\manus-watcher"
```

After installation, edit `C:\Users\jlear\dev\manus-watcher\.env` and explicitly enter both `MANUS_API_KEY` and `GITHUB_PAT`. The watcher is designed to prompt for a PAT when one is needed rather than silently assuming access, but the recommended steady-state setup is to keep the secrets in the local `.env` file so they do not end up in shell history.

The configuration file at `C:\Users\jlear\dev\manus-watcher\config\manus-watcher.toml` should then be reviewed for repository names, polling intervals, branch prefixes, and the preferred browser-opening behavior for waiting or failed tasks.

| Local file | What you should set |
|---|---|
| `.env` | `MANUS_API_KEY` and `GITHUB_PAT` |
| `config\manus-watcher.toml` | Repository owner, repository name, base branch, and polling behavior |
| `~/.manus-watcher/state.db` | Created automatically; do not edit manually |
| `~/.manus-watcher/prompts/` | Receives prompt files for waiting, error, and branch events |

## Validation and first run

Before turning the daemon loose, validate both APIs locally. This checks whether the Manus key can retrieve recent tasks and whether the GitHub token can access the configured repository.

```powershell
Set-Location "C:\Users\jlear\dev\manus-watcher"
& "C:\Users\jlear\dev\manus-watcher\.venv\Scripts\python.exe" -m manus_watcher.cli --config "C:\Users\jlear\dev\manus-watcher\config\manus-watcher.toml" --env-file "C:\Users\jlear\dev\manus-watcher\.env" validate
```

You can run a single polling cycle for a dry run, which is useful after you edit the config or want to inspect the first set of prompt files.

```powershell
Set-Location "C:\Users\jlear\dev\manus-watcher"
& "C:\Users\jlear\dev\manus-watcher\.venv\Scripts\python.exe" -m manus_watcher.cli --config "C:\Users\jlear\dev\manus-watcher\config\manus-watcher.toml" --env-file "C:\Users\jlear\dev\manus-watcher\.env" run-once
```

For normal operation, use the launcher script.

```powershell
PowerShell -ExecutionPolicy Bypass -File "C:\Users\jlear\dev\manus-watcher\scripts\run_windows.ps1" -ProjectRoot "C:\Users\jlear\dev\manus-watcher" -ConfigPath "C:\Users\jlear\dev\manus-watcher\config\manus-watcher.toml" -EnvPath "C:\Users\jlear\dev\manus-watcher\.env"
```

## Running at logon instead of cron

Because the design is local and Windows-first, the recommended always-on approach is Task Scheduler rather than cron. The included registration helper creates a task that launches the watcher at logon, which is enough for a workstation-resident operator daemon.

```powershell
PowerShell -ExecutionPolicy Bypass -File "C:\Users\jlear\dev\manus-watcher\scripts\register_task_scheduler.ps1" -ProjectRoot "C:\Users\jlear\dev\manus-watcher" -TaskName "manus-watcher"
```

This keeps the watcher attached to the desktop session so toast notifications appear where the operator can act on them.

## macOS and Linux equivalents

The repository targets Windows 11 first, but the core daemon is cross-platform Python. If you want a development loop on macOS or Linux, create a virtual environment, install the package, copy the sample files, and run the same CLI module. On non-Windows systems the daemon falls back to console notifications unless you extend the notification transport.

```bash
cd /home/ubuntu/manus-watcher
python3.11 -m venv .venv
/home/ubuntu/manus-watcher/.venv/bin/python -m pip install --upgrade pip
/home/ubuntu/manus-watcher/.venv/bin/python -m pip install -e /home/ubuntu/manus-watcher
cp /home/ubuntu/manus-watcher/.env.example /home/ubuntu/manus-watcher/.env
mkdir -p /home/ubuntu/manus-watcher/config
cp /home/ubuntu/manus-watcher/config.example.toml /home/ubuntu/manus-watcher/config/manus-watcher.toml
/home/ubuntu/manus-watcher/.venv/bin/python -m manus_watcher.cli --config /home/ubuntu/manus-watcher/config/manus-watcher.toml --env-file /home/ubuntu/manus-watcher/.env run-once
```

## Event model

The daemon emits a small set of local event types, all of which are deduplicated in SQLite. Deduplication matters because polling is frequent and the operator should only be interrupted when something materially changes.

| Event type | Trigger | Default action |
|---|---|---|
| `task_waiting` | Task status changed to `waiting` | Show toast, write prompt file, open task URL |
| `task_error` | Task status changed to `error` | Show toast, write prompt file, open task URL |
| `task_completed` | Task status changed to `stopped` | Show toast and write prompt file |
| `branch_updated` | A watched `manus/*` branch head SHA changed | Show toast and write prompt file |

## Notes on credentials and safety

The watcher stores state locally in SQLite, but it should not commit secrets. Keep `MANUS_API_KEY` and `GITHUB_PAT` only in the local `.env` file or in local environment variables. For private repositories, the GitHub branches endpoint requires a token with repository contents read access.[3] The current implementation treats a task entering `waiting` as a strong signal that the agent needs operator input, because the Manus task lifecycle documents `waiting` as a paused state that requires user input or confirmation.[1] [2]

## Development and tests

You can run the unit tests with the Python standard library test runner.

```bash
cd /home/ubuntu/manus-watcher
PYTHONPATH=/home/ubuntu/manus-watcher/src /home/ubuntu/manus-watcher/.venv/bin/python -m unittest discover -s /home/ubuntu/manus-watcher/tests -v
```

The equivalent PowerShell command is shown below.

```powershell
Set-Location "C:\Users\jlear\dev\manus-watcher"
$env:PYTHONPATH = "C:\Users\jlear\dev\manus-watcher\src"
& "C:\Users\jlear\dev\manus-watcher\.venv\Scripts\python.exe" -m unittest discover -s "C:\Users\jlear\dev\manus-watcher\tests" -v
```

## Push preparation

If you are pushing manually to the target GitHub repository, initialize Git, create the main branch, and add the remote.

```powershell
Set-Location "C:\Users\jlear\dev\manus-watcher"
git init
git branch -M main
git remote add origin "https://github.com/a-programmers-programmer/manus-watcher.git"
git add .
git commit -m "Initial local-only manus-watcher daemon"
git push -u origin main
```

If you want me to push directly, bind the target folder or provide an authenticated browser session or Git credentials so I can perform the remote operation safely from the correct context.

## References

[1]: https://open.manus.im/docs/v2/list-tasks "task.list - Manus API"
[2]: https://open.manus.im/docs/v2/get-task "task.detail - Manus API"
[3]: https://docs.github.com/en/rest/branches/branches "REST API endpoints for branches - GitHub Docs"
[4]: https://github.com/Windos/BurntToast/blob/main/Help/New-BurntToastNotification.md "New-BurntToastNotification - BurntToast"
