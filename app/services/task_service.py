"""Task Service —— 状态机/生命周期的**唯一入口**（docs/03 §3、docs/02 §2）。

强制不变量：
  #1 NeedsInput 必带问题（request_input 要求 question）
  #3 Running→Done 不允许直连：accept() 只接受 REVIEW（由状态机表保证）
  #4 进入 Failed 必附人话原因（fail() 要求 reason）
所有流转都落 Event Log（事实来源）；Activity 人话进展也作为事件落库。
本服务不碰引擎——引擎交互在 Dispatcher，由它回调本服务推进状态。
"""
from __future__ import annotations

import os
import uuid
from typing import List, Optional

from app.domain.events import EventType
from app.domain.task import (
    Task, TaskStatus, assert_transition, title_from_goal,
)
from app.store.event_store import EventStore


class TaskService:
    def __init__(self, store: EventStore):
        self.store = store

    # —— 创建与派发 ——
    def create_task(self, workspace_id: str, goal: str, priority: str = "normal",
                    qca_model: Optional[str] = None,
                    context: Optional[List[str]] = None,
                    acceptance: Optional[str] = None,
                    project_id: Optional[str] = None,
                    schedule_id: Optional[str] = None) -> Task:
        """建任务（task.create 意图）。初始 DRAFT。可挂在某项目下（ADR-017）。
        schedule_id：若由定时任务触发，标记来源调度（ADR-082）。
        qca_model：QCA 执行模型（创建时写入 task.json，之后不可改）。"""
        task_id = "task_" + uuid.uuid4().hex[:12]
        self.store.append_event(task_id, EventType.TASK_CREATED, {
            "workspace_id": workspace_id, "goal": goal,
            "title": title_from_goal(goal), "priority": priority,
            "qca_model": qca_model,
            "context": context or [],
            "acceptance": acceptance, "project_id": project_id, "schedule_id": schedule_id,
        })
        task = self.store.get_task(task_id)
        assert task is not None
        return task

    def submit(self, task_id: str, sufficient: bool = True) -> Task:
        """派出：DRAFT→TRIAGE→(信息充足)QUEUED。

        Walking Skeleton 走 happy path：sufficient=True 直接排队。
        sufficient=False 则进 CLARIFYING（需澄清），由 provide_clarification 续。
        """
        self._transition(task_id, TaskStatus.TRIAGE, "已收到，正在分诊")
        self.activity(task_id, "正在判断信息是否充足…")
        if sufficient:
            self._transition(task_id, TaskStatus.QUEUED, "信息充足，已排队等待执行")
        else:
            self._transition(task_id, TaskStatus.CLARIFYING, "信息不足，需要你补充关键信息")
        return self._task(task_id)

    def set_priority(self, task_id: str, priority: str) -> Task:
        """改优先级（task.set_priority 意图，不改状态）。"""
        if priority not in ("low", "normal", "high"):
            raise ValueError("priority 必须是 low|normal|high")
        self.store.append_event(task_id, EventType.PRIORITY_CHANGED, {"priority": priority})
        self.activity(task_id, f"优先级已调整为 {priority}")
        return self._task(task_id)

    def request_clarification(self, task_id: str, question: str) -> None:
        """Triage 判定信息不足时，登记一次性澄清问题（task 已在 CLARIFYING，不改状态）。"""
        self.store.append_event(task_id, EventType.INPUT_REQUESTED,
                                {"question": question, "options": [], "kind": "clarify"})

    def provide_clarification(self, task_id: str, answer: str) -> Task:
        self.store.append_event(task_id, EventType.INPUT_PROVIDED, {"answer": answer})
        self._transition(task_id, TaskStatus.QUEUED, "已收到补充信息，重新排队")
        return self._task(task_id)

    # —— 执行期（由 Dispatcher 回调）——
    def mark_running(self, task_id: str, engine: str, run_id: str) -> Task:
        self.store.append_event(task_id, EventType.RUN_DISPATCHED, {"engine": engine, "run_id": run_id})
        self._transition(task_id, TaskStatus.RUNNING, "开始执行")
        return self._task(task_id)

    def activity(self, task_id: str, text: str, *, process: bool = False, deliverable: bool = False) -> None:
        """人话进展（Narrator 投影的素材），不改状态。
        process=True：过程叙述，任务页对话默认折叠/不入历史会话。
        deliverable=True：本轮正式交付，刷新后仍展示。"""
        if not (text or "").strip():
            return
        payload = {"text": text}
        if process:
            payload["process"] = True
        if deliverable:
            payload["deliverable"] = True
        # QCA 续传 SSE 偶发回放旧轮 → 与上一条 ACTIVITY 同文则跳过（同轮相邻重复；跨轮允许同文案）
        for e in reversed(self.store.get_events(task_id)):
            if e.type == EventType.ACTIVITY:
                prev = e.payload or {}
                if (prev.get("text") or "") == text:
                    # 同文升级：过程 → 交付，仍追加（conversation 只取 deliverable）
                    if deliverable and prev.get("process") and not prev.get("deliverable"):
                        break
                    return
                break
        self.store.append_event(task_id, EventType.ACTIVITY, payload)

    def record_run_event(self, task_id: str, kind: str, text: str = "", data: Optional[dict] = None) -> None:
        """归一化引擎事件存档（Trace，按需下钻），不直接驱动状态。"""
        self.store.append_event(task_id, EventType.RUN_EVENT, {"kind": kind, "text": text, "data": data or {}})

    def add_artifact(self, task_id: str, kind: str, ref: str,
                     name: Optional[str] = None, preview: Optional[str] = None) -> None:
        self.store.append_event(task_id, EventType.ARTIFACT, {
            "kind": kind, "ref": ref, "name": name, "preview": preview,
        })

    # —— HITL ——
    def request_input(self, task_id: str, question: str, options: Optional[List[str]] = None) -> Task:
        """卡点：RUNNING→NEEDS_INPUT。不变量 #1：必带问题。"""
        if not question or not question.strip():
            raise ValueError("NeedsInput 必须带一个用户能懂的问题（不变量 #1）")
        self.store.append_event(task_id, EventType.INPUT_REQUESTED, {"question": question, "options": options or []})
        self._transition(task_id, TaskStatus.NEEDS_INPUT, "需要你介入")
        try:
            from app.notify.webhook import notify_action_required
            t = self._task(task_id)
            base = os.environ.get("OPERRA_APP_URL", "").strip()
            notify_action_required(task_id=task_id, title=t.title, question=question, app_url=base)
        except Exception:  # noqa: BLE001
            pass
        return self._task(task_id)

    def provide_input(self, task_id: str, answer: str, via: Optional[str] = None) -> Task:
        payload: dict = {"answer": answer}
        if via:
            payload["via"] = via
        self.store.append_event(task_id, EventType.INPUT_PROVIDED, payload)
        self._transition(task_id, TaskStatus.RUNNING, "已收到你的回应，继续执行")
        return self._task(task_id)

    # —— 验收 ——
    def to_review(self, task_id: str) -> Task:
        """产物就绪：RUNNING→REVIEW。"""
        self._transition(task_id, TaskStatus.REVIEW, "产物就绪，待你验收")
        return self._task(task_id)

    def accept(self, task_id: str) -> Task:
        """验收通过：REVIEW→DONE（不变量 #3：只能从 REVIEW 进）。"""
        self._transition(task_id, TaskStatus.DONE, "已验收完成")
        return self._task(task_id)

    def revise(self, task_id: str, feedback: str, via: Optional[str] = None) -> Task:
        """要求修改：REVIEW→RUNNING（带反馈）。"""
        payload: dict = {"answer": feedback, "kind": "revise"}
        if via:
            payload["via"] = via
        self.store.append_event(task_id, EventType.INPUT_PROVIDED, payload)
        self._transition(task_id, TaskStatus.RUNNING, "按你的反馈修改")
        return self._task(task_id)

    def reopen(self, task_id: str, feedback: str, via: Optional[str] = None) -> Task:
        """对已结束的任务追加指令 → 重新打开继续干（任务永远可追加，ADR-075）：terminal→RUNNING。"""
        payload: dict = {"answer": feedback, "kind": "revise"}
        if via:
            payload["via"] = via
        self.store.append_event(task_id, EventType.INPUT_PROVIDED, payload)
        self._transition(task_id, TaskStatus.RUNNING, "你追加了新指令，重新开工")
        return self._task(task_id)

    def continue_for_followup(self, task_id: str) -> Task:
        """执行期追加了新指令 → 本轮收尾后把任务拉回 RUNNING 接着执行（不追加新指令事件）。"""
        self._transition(task_id, TaskStatus.RUNNING, "继续执行你追加的指令")
        return self._task(task_id)

    # —— 终止 ——
    def cancel(self, task_id: str) -> Task:
        self._transition(task_id, TaskStatus.CANCELLED, "用户放弃")
        return self._task(task_id)

    def fail(self, task_id: str, reason: str) -> Task:
        """失败：→FAILED。不变量 #4：必附人话原因。"""
        if not reason or not reason.strip():
            raise ValueError("进入 Failed 必须附人话失败原因（不变量 #4）")
        self.store.append_event(task_id, EventType.FAILED, {"reason": reason})
        self._transition(task_id, TaskStatus.FAILED, reason)
        return self._task(task_id)

    # —— 内部 ——
    def _transition(self, task_id: str, to: TaskStatus, reason: str) -> None:
        task = self._task(task_id)
        assert_transition(task.status, to)  # 违反状态机 → InvalidTransition
        self.store.append_event(task_id, EventType.STATUS_CHANGED, {
            "from": task.status.value, "to": to.value, "reason": reason,
        })

    def _task(self, task_id: str) -> Task:
        task = self.store.get_task(task_id)
        if task is None:
            raise KeyError(f"任务不存在: {task_id}")
        return task
