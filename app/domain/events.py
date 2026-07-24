"""领域事件类型（Event Log 是事实来源，ADR-004）。

这是**协调层/Task 级**的领域事件，区别于引擎适配器吐出的归一化 `RunEvent`
（见 app/engine/adapter.py）。Dispatcher 会把 RunEvent 翻译成这里的领域事件
并落 Event Log；Task 状态、Activity（人话进展）都由这些事件派生/投影出来。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


class EventType:
    """领域事件类型常量。"""
    TASK_CREATED = "task.created"             # payload: {goal, title, priority, ...}
    STATUS_CHANGED = "task.status_changed"    # payload: {from, to, reason?}
    PRIORITY_CHANGED = "task.priority_changed"  # payload: {priority}
    ACTIVITY = "task.activity"                # payload: {text}  人话进展（Narrator）
    RUN_DISPATCHED = "task.run_dispatched"    # payload: {engine, run_id}
    ARTIFACT = "task.artifact"                # payload: {kind, ref, name?, preview?}
    INPUT_REQUESTED = "task.input_requested"  # payload: {question, options?}
    INPUT_PROVIDED = "task.input_provided"    # payload: {answer}
    FAILED = "task.failed"                    # payload: {reason}  人话失败原因（不变量 #4）
    # 引擎原始事件存档（Trace，按需下钻；不直接驱动状态）
    RUN_EVENT = "run.event"                   # payload: {kind, text, data}


@dataclass
class Event:
    """一条已持久化的领域事件。"""
    task_id: str
    type: str
    payload: Dict[str, Any] = field(default_factory=dict)
    seq: int = 0            # 该 task 内自增序号（1 起）
    ts: str = ""            # ISO8601 UTC
    id: Optional[int] = None  # 全局自增主键（落库后赋值）
