"""Task 状态机与领域实体（落地 docs/02-domain-model.md §2）。

这是整个产品的心脏：所有 UI/通知/协调逻辑都围绕 Task 状态机。
本模块零依赖（纯标准库），只定义「状态、合法流转、不变量、用户可见桶」。
状态流转的**唯一入口**是 services/task_service.py（不要在别处直接改 status）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Set


class TaskStatus(str, Enum):
    """内部细粒度状态（11 态，docs/02 §2）。"""
    DRAFT = "draft"
    TRIAGE = "triage"
    CLARIFYING = "clarifying"
    QUEUED = "queued"
    RUNNING = "running"
    NEEDS_INPUT = "needs_input"
    REVIEW = "review"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SCHEDULED = "scheduled"


# —— 用户可见状态分组（4+1 桶，ADR-005）——
class VisibleBucket(str, Enum):
    RUNNING = "running"                  # 🔵 进行中（平台在干）
    ACTION_REQUIRED = "action_required"  # 🟠 需要你（置顶）
    READY = "ready"                      # 🟢 待验收
    DONE = "done"                        # ⚪ 已完成
    ERROR = "error"                      # 🔴 出错
    DRAFT = "draft"                      # 入口态，不占看板主视图
    SCHEDULED = "scheduled"              # 入口态


_BUCKET_OF: Dict[TaskStatus, VisibleBucket] = {
    TaskStatus.DRAFT: VisibleBucket.DRAFT,
    TaskStatus.TRIAGE: VisibleBucket.RUNNING,
    TaskStatus.QUEUED: VisibleBucket.RUNNING,
    TaskStatus.RUNNING: VisibleBucket.RUNNING,
    TaskStatus.CLARIFYING: VisibleBucket.ACTION_REQUIRED,
    TaskStatus.NEEDS_INPUT: VisibleBucket.ACTION_REQUIRED,
    TaskStatus.REVIEW: VisibleBucket.READY,
    TaskStatus.DONE: VisibleBucket.DONE,
    TaskStatus.CANCELLED: VisibleBucket.DONE,   # 已完成视图里归档
    TaskStatus.FAILED: VisibleBucket.ERROR,
    TaskStatus.SCHEDULED: VisibleBucket.SCHEDULED,
}


def bucket_of(status: TaskStatus) -> VisibleBucket:
    """内部态 → 用户可见桶（看板分组用）。"""
    return _BUCKET_OF[status]


# —— 合法状态流转（docs/02 §2 的状态机）——
# 关键不变量 #3：Running → Done 不允许直连，必须经过 Review。
_TRANSITIONS: Dict[TaskStatus, Set[TaskStatus]] = {
    TaskStatus.DRAFT: {TaskStatus.TRIAGE, TaskStatus.CANCELLED},
    TaskStatus.TRIAGE: {TaskStatus.QUEUED, TaskStatus.CLARIFYING, TaskStatus.FAILED, TaskStatus.CANCELLED},
    TaskStatus.CLARIFYING: {TaskStatus.TRIAGE, TaskStatus.QUEUED, TaskStatus.CANCELLED},
    TaskStatus.QUEUED: {TaskStatus.RUNNING, TaskStatus.CANCELLED, TaskStatus.FAILED},
    TaskStatus.RUNNING: {TaskStatus.NEEDS_INPUT, TaskStatus.REVIEW, TaskStatus.FAILED, TaskStatus.CANCELLED},
    TaskStatus.NEEDS_INPUT: {TaskStatus.RUNNING, TaskStatus.FAILED, TaskStatus.CANCELLED},
    TaskStatus.REVIEW: {TaskStatus.DONE, TaskStatus.RUNNING, TaskStatus.CANCELLED},
    TaskStatus.SCHEDULED: {TaskStatus.CANCELLED},
    # 「终态」可被追加指令重新打开（任务永远可追加，ADR-075）：→RUNNING
    TaskStatus.DONE: {TaskStatus.RUNNING},
    TaskStatus.FAILED: {TaskStatus.RUNNING},
    TaskStatus.CANCELLED: {TaskStatus.RUNNING},
}

TERMINAL: Set[TaskStatus] = {TaskStatus.DONE, TaskStatus.FAILED, TaskStatus.CANCELLED}


class InvalidTransition(Exception):
    """非法状态流转（违反状态机）。"""
    def __init__(self, frm: TaskStatus, to: TaskStatus):
        self.frm, self.to = frm, to
        super().__init__(f"非法状态流转：{frm.value} → {to.value}")


def can_transition(frm: TaskStatus, to: TaskStatus) -> bool:
    return to in _TRANSITIONS.get(frm, set())


def assert_transition(frm: TaskStatus, to: TaskStatus) -> None:
    if not can_transition(frm, to):
        raise InvalidTransition(frm, to)


@dataclass
class Task:
    """用户可见的一等抽象（核心字段见 docs/02 §3）。
    Run / Agent 是实现细节，不进本模型。
    """
    id: str
    workspace_id: str
    goal: str
    status: TaskStatus = TaskStatus.DRAFT
    title: str = ""                       # 从 goal 自动生成的短标题
    priority: str = "normal"              # low | normal | high
    acceptance: Optional[str] = None      # 验收标准
    context: List[str] = field(default_factory=list)
    qca_model: Optional[str] = None       # QCA 执行模型（创建时选定，不可变更）
    due_at: Optional[str] = None
    parent_task_id: Optional[str] = None
    project_id: Optional[str] = None      # 所属项目（ADR-017）；可游离（None）
    schedule_id: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""
    seen_at: str = ""                     # 用户最后查看到的进度时间戳（红点：updated_at > seen_at）

    @property
    def bucket(self) -> VisibleBucket:
        return bucket_of(self.status)

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL


def title_from_goal(goal: str, limit: int = 40) -> str:
    """从 goal 生成短标题：取首行/首句，截断（超长加省略号，避免标题被硬切看着突兀）。"""
    first = goal.strip().splitlines()[0] if goal.strip() else ""
    for sep in ("。", ".", "，", ",", "\n"):
        if sep in first:
            first = first.split(sep, 1)[0]
            break
    first = first.strip()
    if not first:
        return "未命名任务"
    return first if len(first) <= limit else first[:limit].rstrip() + "…"
