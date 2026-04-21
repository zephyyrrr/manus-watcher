# manus-watcher update summary

The repository was updated on top of `main` at commit `dc8cd20` to address the requested scheduler, reply CLI, waiting-task classification, and branch-watcher gaps.

## Implemented changes

| Area | What changed |
| --- | --- |
| Windows scheduler registration | Rewrote `scripts/register_task_scheduler.ps1` to remove fragile line-continuation usage, validate required paths, launch `scripts/run_windows.ps1` via `powershell.exe`, and register restart-on-failure settings with `-RestartCount 3` and `-RestartInterval 1 minute`. |
| Reply CLI | Added `src/manus_watcher/reply.py` and the `manus-reply` console entry point. The command now supports `manus-reply <task_id>`, hidden input via `getpass.getpass()`, `--from-file`, `--message`, and `manus-reply list`. It records which endpoint succeeded, appending the working endpoint path into the task prompt file. |
| Reply endpoint behavior | The CLI now tries `POST /tasks/{id}/continue`, then `/reply`, then `/respond`, and finally falls back to the documented `POST /v2/task.sendMessage` API if the legacy-style endpoints do not succeed. |
| Waiting-task classifier | The daemon now fetches waiting-message context from `task.listMessages`, classifies waiting tasks as `credential-needed` or `content-question`, writes that classification into the prompt file, and errs toward `credential-needed` when the signal is ambiguous or the wait type is not a plain message question. |
| Credential-safe notifications | Credential-needed toasts no longer include the waiting message content. They instead direct the user to run `manus-reply <task_id>` with hidden terminal input. |
| Draft generation for content questions | For content-question waits, the dispatcher attempts to run `claude -p` with repository context from `github.repositories[0]` by cloning the configured repo into a temporary directory, then appends the generated draft into the prompt file. If `claude` is unavailable, the prompt file records that fact instead of failing silently. |
| Branch watcher auto-review | Watched branch updates now trigger on both newly seen heads and changed heads. For matching watched prefixes, the dispatcher attempts an automated `claude -p` review and saves the review beside the prompt files as a separate Markdown artifact. |
| Configurable branch prefixes | Added support for `branch_prefixes = ["manus/", "feat/"]` while preserving backward compatibility with the existing single `branch_prefix` setting. |
| Packaging and console scripts | Added `setup.py` so standard package installs reliably create the `manus-watcher` and `manus-reply` console scripts in environments where `pyproject.toml` metadata alone was not being honored. |
| Tests | Expanded `tests/test_core.py` to cover branch-prefix handling and waiting-message classification. |

## Files changed

| File | Purpose |
| --- | --- |
| `scripts/register_task_scheduler.ps1` | Fixed scheduler registration and restart behavior |
| `src/manus_watcher/reply.py` | New reply CLI |
| `src/manus_watcher/providers/manus.py` | Waiting-message retrieval from Manus |
| `src/manus_watcher/daemon.py` | Waiting classification and branch-head detection updates |
| `src/manus_watcher/notifications.py` | Prompt writing, drafting, private toasts, and branch review artifacts |
| `src/manus_watcher/config.py` | Configurable watched branch prefixes |
| `src/manus_watcher/providers/github.py` | Multi-prefix branch filtering |
| `src/manus_watcher/events.py` | Safer waiting-event messaging |
| `config.example.toml` | Example `branch_prefixes` usage |
| `pyproject.toml` | `manus-reply` console script |
| `setup.py` | Reliable packaging metadata and entry points |
| `tests/test_core.py` | Regression coverage for new behavior |

## Validation performed

| Check | Result |
| --- | --- |
| `PYTHONPATH=/home/ubuntu/manus-watcher/src python3.11 -m unittest discover -s tests -v` | Passed |
| `PYTHONPATH=/home/ubuntu/manus-watcher/src python3.11 -m compileall src` | Passed |
| `python3.11 -m pip install .` | Succeeded after adding `setup.py` |
| `/home/ubuntu/.local/bin/manus-reply --help` | Succeeded |
| `/home/ubuntu/.local/bin/manus-watcher --help` | Succeeded |

## Notes

The sandbox does not currently have a `claude` executable installed, so the new drafting and review pathways were implemented with graceful fallback behavior. On a machine where `claude` is available, the daemon will attempt to generate those artifacts automatically.
