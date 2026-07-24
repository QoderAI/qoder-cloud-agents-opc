"""ProjectService —— 项目生命周期 + 「项目状态」推导（ADR-017）。

项目状态（中性统计：任务计数 / 未结数 / 最近完成）由项目下的 Task 实时推导，不存死值。
注：原「健康度 / 下一步 / 风险」等复杂状态已删（ADR-076/077）。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List, Optional

from app.domain.project import Project, ProjectStatus
from app.domain.task import Task, TaskStatus, VisibleBucket, bucket_of, TERMINAL
from app.store.event_store import EventStore


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# 非终态 = 开放回路（还没收口）
# 「未结」= 还在路上或等你的；**有结果(REVIEW)即视为完成**，不再算未结（ADR-079：DONE 折叠）
_OPEN = {TaskStatus.TRIAGE, TaskStatus.CLARIFYING, TaskStatus.QUEUED,
         TaskStatus.RUNNING, TaskStatus.NEEDS_INPUT}


class ProjectService:
    def __init__(self, store: EventStore):
        self.store = store

    DEFAULT_PROJECT_NAME = "收件箱"

    NAME_MAX = 120

    def create_project(self, workspace_id: str, name: str, goal: str = "") -> Project:
        # 防御性归一：空/全空白名 → 默认名；超长截断（避免空白卡片 / 异常仓库名）。覆盖所有入口（API/Oopz/MCP）。
        name = (name or "").strip()[:self.NAME_MAX] or "未命名项目"
        goal = (goal or "").strip()
        p = Project(id="proj_" + uuid.uuid4().hex[:10], workspace_id=workspace_id,
                    name=name, goal=goal, created_at=_now(), updated_at=_now())
        self.store.create_project(p)
        return p

    def default_project(self, workspace_id: str) -> Project:
        """无指定项目的零散任务的归属（get-or-create「收件箱」）。"""
        for p in self.store.list_projects(workspace_id):
            if p.name == self.DEFAULT_PROJECT_NAME:
                return p
        return self.create_project(workspace_id, self.DEFAULT_PROJECT_NAME, "未归类的零散任务")

    def list_status(self, workspace_id: str) -> List[ProjectStatus]:
        # Derive from the same project snapshot returned by list_projects.
        # Looking it up again through the mutable workspace index creates a
        # TOCTOU window during repair/create and used to leak None into the API.
        return [self._derive(p, self.store.tasks_of_project(p.id))
                for p in self.store.list_projects(workspace_id)]

    def status(self, project_id: str) -> Optional[ProjectStatus]:
        p = self.store.get_project(project_id)
        if not p:
            return None
        tasks = self.store.tasks_of_project(project_id)
        return self._derive(p, tasks)

    # —— 中性统计推导（健康度/下一步/风险等复杂状态已删，ADR-076/077）——
    def _derive(self, project: Project, tasks: List[Task]) -> ProjectStatus:
        counts: dict = {}
        for t in tasks:
            b = bucket_of(t.status).value
            counts[b] = counts.get(b, 0) + 1
        open_loops = [t for t in tasks if t.status in _OPEN]
        # 完成 = 有结果(REVIEW) 或 已收下(DONE)——「有结果即完成」
        done = [t for t in tasks if t.status in (TaskStatus.REVIEW, TaskStatus.DONE)]
        return ProjectStatus(
            project=project, counts=counts,
            open_loops=len(open_loops), recent_done=[t.title for t in done[:5]],
        )
