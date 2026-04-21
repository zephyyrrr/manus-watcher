from __future__ import annotations

from manus_watcher.models import CorrelatedContext, GitHubBranch, ManusTask, WatchEvent


WAITING_SEVERITY = "warning"
ERROR_SEVERITY = "error"
INFO_SEVERITY = "info"
SUCCESS_SEVERITY = "success"


def build_task_waiting_event(
    task: ManusTask,
    context: CorrelatedContext | None = None,
    *,
    classification: str,
    waiting_message: str = "",
    waiting_for_event_type: str = "",
    waiting_description: str = "",
    detected_while_running: bool = False,
    dedupe_token: str | None = None,
) -> WatchEvent:
    target = f" for {context.repository_full_name}" if context and context.repository_full_name else ""
    if detected_while_running:
        title = f"Manus task appears blocked mid-run{target}"
        if classification == "credential-needed":
            body = (
                f"A running task emitted a new assistant message that likely needs credentials or confirmation. "
                f"Run `manus-reply {task.id}` and enter the response with hidden input."
            )
        else:
            body = "A running task asked a content question mid-run. A draft response will be prepared in the prompt file for review."
    else:
        title = f"Manus task is waiting{target}"
        if classification == "credential-needed":
            body = f"A waiting task likely needs credentials or confirmation. Run `manus-reply {task.id}` and enter the response with hidden input."
        else:
            body = "A waiting task asked a content question. A draft response will be prepared in the prompt file for review."
    metadata = {
        "task_id": task.id,
        "status": task.status,
        "updated_at": task.updated_at,
        "classification": classification,
        "detected_while_running": detected_while_running,
    }
    if waiting_for_event_type:
        metadata["waiting_for_event_type"] = waiting_for_event_type
    if waiting_description:
        metadata["waiting_description"] = waiting_description
    if waiting_message:
        metadata["waiting_message"] = waiting_message
    return WatchEvent(
        event_type="task_waiting",
        dedupe_key=f"task_waiting:{task.id}:{dedupe_token or task.updated_at}",
        title=title,
        body=body,
        severity=WAITING_SEVERITY,
        task=task,
        context=context,
        action_url=task.task_url,
        metadata=metadata,
    )


def build_task_error_event(task: ManusTask, context: CorrelatedContext | None = None) -> WatchEvent:
    return WatchEvent(
        event_type="task_error",
        dedupe_key=f"task_error:{task.id}:{task.updated_at}",
        title="Manus task failed",
        body=f"{task.title} entered an error state and needs review.",
        severity=ERROR_SEVERITY,
        task=task,
        context=context,
        action_url=task.task_url,
        metadata={"task_id": task.id, "status": task.status, "updated_at": task.updated_at},
    )


def build_task_completed_event(task: ManusTask, context: CorrelatedContext | None = None) -> WatchEvent:
    target = f" on {context.repository_full_name}" if context and context.repository_full_name else ""
    return WatchEvent(
        event_type="task_completed",
        dedupe_key=f"task_completed:{task.id}:{task.updated_at}",
        title=f"Manus task stopped{target}",
        body=f"{task.title} is no longer running. Inspect the task and associated branch output.",
        severity=SUCCESS_SEVERITY,
        task=task,
        context=context,
        action_url=task.task_url,
        metadata={"task_id": task.id, "status": task.status, "updated_at": task.updated_at},
    )


def build_branch_updated_event(branch: GitHubBranch) -> WatchEvent:
    return WatchEvent(
        event_type="branch_updated",
        dedupe_key=f"branch_updated:{branch.repository_full_name}:{branch.name}:{branch.sha}",
        title="A watched branch advanced",
        body=f"{branch.repository_full_name}:{branch.name} moved to {branch.sha[:10]}. An automated review will be prepared when possible.",
        severity=INFO_SEVERITY,
        branch=branch,
        action_url=branch.compare_url or branch.html_url,
        metadata={"repository": branch.repository_full_name, "branch": branch.name, "sha": branch.sha},
    )
