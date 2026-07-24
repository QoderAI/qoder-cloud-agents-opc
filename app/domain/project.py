"""Project（项目）—— 一等抽象（ADR-017）。

Task = 一次委托的活；Project = 生意里一条持续的线（一个产品/客户/渠道/增长项目），
有目标、持续累积 Task。
注：原「健康度（在轨/有风险/停滞…）」已删（ADR-077：不展示复杂状态，只留中性统计）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


@dataclass
class Project:
    id: str
    workspace_id: str
    name: str
    goal: str = ""                 # 结果级目标（如「这个 SaaS 做到 1 万 MRR」）
    created_at: str = ""
    updated_at: str = ""
    archived: bool = False
    system: bool = False           # 工作区级隐藏项目（存文件历史/记忆/偏好），不在首页项目墙显示


@dataclass
class ProjectStatus:
    """项目活卡（中性统计，由 Task 推导）。"""
    project: Project
    counts: dict = field(default_factory=dict)        # bucket -> n
    open_loops: int = 0                               # 未收口（非终态）任务数
    recent_done: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        p = self.project
        return {
            "id": p.id, "name": p.name, "goal": p.goal,
            "counts": self.counts, "open_loops": self.open_loops,
            "recent_done": self.recent_done,
        }
