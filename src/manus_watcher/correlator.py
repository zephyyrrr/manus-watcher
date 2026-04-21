from __future__ import annotations

import re
from dataclasses import dataclass

from manus_watcher.models import CorrelatedContext, GitHubBranch, ManusTask


_slug_pattern = re.compile(r"[^a-z0-9]+")


@dataclass(slots=True)
class Correlator:
    def slugify(self, value: str) -> str:
        return _slug_pattern.sub("-", value.lower()).strip("-")

    def correlate_task_to_branch(self, task: ManusTask, branches: list[GitHubBranch]) -> CorrelatedContext | None:
        task_slug = self.slugify(task.title)
        best: CorrelatedContext | None = None
        for branch in branches:
            branch_slug = self.slugify(branch.name)
            score = 0.0
            reason = None
            if task_slug and task_slug in branch_slug:
                score += 0.7
                reason = "task-title-contained-in-branch"
            task_id_hint = task.id[-8:].lower() if len(task.id) >= 8 else task.id.lower()
            if task_id_hint and task_id_hint in branch.name.lower():
                score += 0.5
                reason = "task-id-fragment-contained-in-branch"
            if score == 0:
                continue
            context = CorrelatedContext(
                repository_full_name=branch.repository_full_name,
                branch_name=branch.name,
                reason=reason,
                score=score,
                details={"task_slug": task_slug, "branch_slug": branch_slug},
            )
            if best is None or context.score > best.score:
                best = context
        return best
