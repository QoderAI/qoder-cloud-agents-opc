"""Legacy Scheduler —— 迁移前的本地项目定时任务（ADR-082 / ADR-141）。

到点时可新建 Task，也可续跑固定 Task / QCA 会话；然后把 next_run 推到下一次。
`tick(now)` 是纯逻辑（可测）；server 用后台线程每 ~30s 调一次 `tick(datetime.now())`。
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable, List, Optional

from app.domain.events import EventType
from app.domain.schedule import CONTINUE_TASK, LOCAL_LEGACY, Schedule, next_run
from app.domain.task import TERMINAL, TaskStatus


class Scheduler:
    def __init__(self, store, task_service, dispatch_bg: Callable[[str], None],
                 workspace: str = "ws_default"):
        self.store = store
        self.svc = task_service
        self.dispatch_bg = dispatch_bg     # 派发回调：dispatch_bg(task_id)
        self.workspace = workspace

    def tick(self, now: datetime) -> List[str]:
        """检查所有到点且启用的定时任务，逐个触发。返回本轮关联的 task_id。"""
        fired: List[str] = []
        for d in self.store.all_schedules():
            # 生产计划由 QCA Deployment 调度。本地进程只兼容显式的历史计划，
            # 绝不能在服务启动后再触发一遍造成重复执行。
            if d.get("provider", LOCAL_LEGACY) != LOCAL_LEGACY:
                continue
            if not d.get("enabled", True):
                continue
            nr = d.get("next_run")
            if not nr:
                continue
            try:
                due = datetime.fromisoformat(nr) <= now
            except (ValueError, TypeError):
                continue
            if due:
                tid = self._fire(d, now)
                if tid:
                    fired.append(tid)
        return fired

    def _fire(self, d: dict, now: datetime) -> Optional[str]:
        sched = Schedule.from_dict(d)
        # 先把 next_run 推到下一次（即使派发失败也别原地反复触发）
        try:
            self.store.update_schedule(sched.id, last_run=now.isoformat(),
                                       next_run=next_run(sched, now).isoformat())
        except Exception:  # noqa: BLE001
            pass
        try:
            if sched.run_mode == CONTINUE_TASK:
                return self._continue(sched, now)
            goal = self._maintenance_goal(sched) if sched.target_artifact else sched.goal
            t = self.svc.create_task(self.workspace, goal,
                                     project_id=sched.project_id, schedule_id=sched.id,
                                     qca_model=sched.qca_model or None)
            self.svc.submit(t.id)
            self.dispatch_bg(t.id)
            self._record(sched.id, now, t.id, "created")
            return t.id
        except Exception as exc:  # noqa: BLE001
            self._record(sched.id, now, sched.anchor_task_id or "", "failed", str(exc))
            return None

    @staticmethod
    def _maintenance_goal(sched: Schedule) -> str:
        return (
            f"{sched.goal}\n\n"
            "周期成果维护要求：\n"
            f"- 始终维护项目内同一份交付物：{sched.target_artifact}\n"
            "- 先读取现有内容，在保留仍然有效的信息基础上增量更新。\n"
            "- 不要另建带日期或序号的替代文件；本轮完成后确认该路径可直接交付。"
        )

    def _continue(self, sched: Schedule, now: datetime) -> Optional[str]:
        task = self.store.get_task(sched.anchor_task_id) if sched.anchor_task_id else None
        prompt = self._maintenance_goal(sched)
        if task is None:
            task = self.svc.create_task(self.workspace, prompt,
                                        project_id=sched.project_id, schedule_id=sched.id,
                                        qca_model=sched.qca_model or None)
            self.svc.submit(task.id)
            self.dispatch_bg(task.id)
            self._record(sched.id, now, task.id, "created", anchor_task_id=task.id)
            return task.id

        if task.status == TaskStatus.REVIEW:
            self.svc.revise(task.id, prompt, via="recurring_outcome")
            self.dispatch_bg(task.id)
            action = "continued"
        elif task.status in TERMINAL:
            self.svc.reopen(task.id, prompt, via="recurring_outcome")
            self.dispatch_bg(task.id)
            action = "continued"
        elif task.status in (TaskStatus.RUNNING, TaskStatus.QUEUED, TaskStatus.TRIAGE):
            self.store.append_event(task.id, EventType.INPUT_PROVIDED, {
                "answer": prompt, "kind": "followup", "via": "recurring_outcome",
            })
            action = "queued_followup"
        else:
            # CLARIFYING / NEEDS_INPUT 等需要人的状态不能由周期任务越权回答。
            self._record(sched.id, now, task.id, "skipped", f"waiting:{task.status.value}")
            return task.id
        self._record(sched.id, now, task.id, action)
        return task.id

    def _record(self, schedule_id: str, now: datetime, task_id: str, status: str,
                note: str = "", anchor_task_id: str = "") -> None:
        current = self.store.get_schedule(schedule_id) or {}
        runs = list(current.get("runs") or [])
        entry = {"fired_at": now.isoformat(), "task_id": task_id, "status": status}
        if note:
            entry["note"] = note
        runs.append(entry)
        fields = {"runs": runs[-30:], "last_task_id": task_id}
        if anchor_task_id:
            fields["anchor_task_id"] = anchor_task_id
        try:
            self.store.update_schedule(schedule_id, **fields)
        except Exception:  # noqa: BLE001
            pass
