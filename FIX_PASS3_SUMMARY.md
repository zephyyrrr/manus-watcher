# manus-watcher pass 3 summary

This pass fixes the **blocked-mid-run detection gap** that remained after pass 2.

## Root cause

The watcher only emitted waiting notifications when a task transitioned into `status == "waiting"`. That missed cases where Manus stayed in `status == "running"` while surfacing a new assistant message in the task history that effectively asked the user for input, such as an authentication prompt encountered during a tool call.

## What changed

| File | Change |
| --- | --- |
| `src/manus_watcher/providers/manus.py` | Added richer message-context parsing from `task.listMessages`, including the latest assistant message, its stable signature, and assistant/user recency indices. |
| `src/manus_watcher/daemon.py` | Added running-task inspection logic. When a running task updates, the daemon now checks the latest assistant message for blocked-or-needs-input patterns and emits a `task_waiting` event even if the task status never flipped to `waiting`. |
| `src/manus_watcher/events.py` | Extended waiting events to carry `detected_while_running` metadata, use stable dedupe tokens for mid-run blocks, and present clearer titles/bodies for running-task stalls. |
| `tests/test_core.py` | Added regression tests for mid-run blocking detection, non-blocking running updates, and deduplication by assistant-message signature. |

## Behavioral effect

| Scenario | Before | After |
| --- | --- | --- |
| Task enters explicit `waiting` status | Detected | Still detected |
| Task stays `running` but emits a new assistant message such as "I'm blocked because git clone is asking for a username and password" | Missed | Detected as `task_waiting` |
| Running task posts an ordinary progress update | Could not distinguish | Ignored unless the message looks like a block / user-input request |
| Same blocked assistant message persists across later `updated_at` changes | Could re-trigger if detected naively | Deduped by assistant-message signature |

## Validation

| Command | Result |
| --- | --- |
| `cd /home/ubuntu/manus-watcher-fixpass3-1776807701 && PYTHONPATH=/home/ubuntu/manus-watcher-fixpass3-1776807701/src python3.11 -m unittest discover -s tests -v` | Passed |
| `cd /home/ubuntu/manus-watcher-fixpass3-1776807701 && PYTHONPATH=/home/ubuntu/manus-watcher-fixpass3-1776807701/src python3.11 -m compileall src tests` | Passed |

## Working tree

The updated repository is available at:

`/home/ubuntu/manus-watcher-fixpass3-1776807701`
