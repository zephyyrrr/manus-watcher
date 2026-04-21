from __future__ import annotations

from manus_watcher.models import CorrelatedContext, GitHubBranch, ManusTask, WatchEvent


WAITING_SEVERITY = "warning"
ERROR_SEVERITY = "error"
INFO_SEVERITY = "info"
SUCCESS_SEVERITY = "success"


def build_task_waiting_event(task: ManusTask, context: CorrelatedContext | None = None) -> WatchEvent:
    target = f" for {context.repository_full_name}" if context and context.repository_full_name else ""
    return WatchEvent(
        event_type="task_waiting",
        dedupe_key=f"task_waiting:{task.id}:{task.updated_at}",
        title=f"Manus task is waiting{target}",
        body=f"{task.title} entered waiting state and likely needs your input, credential, or confirmation.",
        severity=WAITING_SEVERITY,
        task=task,
        context=context,
        action_url=task.task_url,
        metadata={"task_id": task.id, "status": task.status, "updated_at": task.updated_at},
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
        title="A Manus branch advanced",
        body=f"{branch.repository_full_name}:{branch.name} moved to {branch.sha[:10]}.",
        severity=INFO_SEVERITY,
        branch=branch,
        action_url=branch.compare_url or branch.html_url,
        metadata={"repository": branch.repository_full_name, "branch": branch.name, "sha": branch.sha},
    )
