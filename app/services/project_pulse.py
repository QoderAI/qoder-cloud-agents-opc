"""Quiet Project Pulse —— 项目最近一次有价值成果的拉取式投影（ADR-142）。"""
from __future__ import annotations

import re
from typing import Optional

from app.domain.events import EventType
from app.domain.task import TaskStatus
from app.engine.resilience import project_deliverable


_MD_LINK = re.compile(r"!?\[([^\]]+)\]\([^)]*\)")
_MARKUP = re.compile(r"[`*_~]+")
_PREFIX = re.compile(r"^(?:[-+*]|\d+[.)])\s+")


def _one_line(text: str, limit: int = 140) -> str:
    """从正式交付中取第一句有信息量的人话；不摘要过程，不调用模型。"""
    projected = project_deliverable(text or "").text
    for raw in projected.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line in ("---", "***"):
            continue
        line = _PREFIX.sub("", line)
        line = _MD_LINK.sub(r"\1", line)
        line = _MARKUP.sub("", line).strip()
        if not line or line.rstrip("：:") in ("结论", "完成项", "交付物", "验证", "风险"):
            continue
        return line if len(line) <= limit else line[:limit].rstrip() + "…"
    return ""


class ProjectPulseService:
    def __init__(self, store):
        self.store = store

    def latest(self, project_id: str) -> Optional[dict]:
        recent = self.recent(project_id, limit=1)
        return recent[0] if recent else None

    def recent(self, project_id: str, limit: int = 8) -> list[dict]:
        """按时间返回最近的成果投影；只读正式交付/Artifact，不把执行独白当成果。"""
        settled = [t for t in self.store.tasks_of_project(project_id)
                   if t.status in (TaskStatus.REVIEW, TaskStatus.DONE)]
        if not settled:
            return []
        settled.sort(key=lambda t: t.updated_at or t.created_at or "", reverse=True)
        outcomes = []
        for task in settled:
            result, artifact = self._evidence(task.id)
            if result or artifact:
                outcomes.append({
                    "task_id": task.id,
                    "title": task.title,
                    "result": result or f"已交付 {artifact['name']}",
                    "updated_at": task.updated_at,
                    "artifact": artifact,
                })
            if len(outcomes) >= max(1, min(limit, 30)):
                break
        # 兼容还没有正式结果契约的老项目：首页至少能诚实显示最近完成项。
        if not outcomes and settled:
            task = settled[0]
            outcomes.append({
                "task_id": task.id, "title": task.title,
                "result": f"已完成「{task.title}」", "updated_at": task.updated_at,
                "artifact": None,
            })
        return outcomes

    def _evidence(self, task_id: str) -> tuple[str, Optional[dict]]:
        result = ""
        artifact = None
        for event in reversed(self.store.get_events(task_id)):
            payload = event.payload or {}
            if artifact is None and event.type == EventType.ARTIFACT:
                artifact = {
                    "name": payload.get("name") or payload.get("ref") or "交付物",
                    "ref": payload.get("ref") or "",
                }
            if not result and event.type == EventType.ACTIVITY and payload.get("deliverable"):
                result = _one_line(payload.get("text") or "")
            if result and artifact is not None:
                break
        return result, artifact
