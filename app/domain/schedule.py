"""定时任务（Schedule）—— Operra 保存的 QCA Deployment 本地投影。

生产时钟在 QCA 云端；本模块只负责校验、cron 转换和人话描述。旧版 local
Scheduler 仍可读取历史记录，但不会触发 ``qca_deployment`` 类型的计划。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from typing import Optional

# 复发类型
INTERVAL = "interval"   # 每 N 分钟（含小时/天，统一折成分钟）
DAILY = "daily"         # 每天 HH:MM
WEEKLY = "weekly"       # 每周 <weekday> HH:MM（weekday 0=周一 … 6=周日）
NEW_TASK = "new_task"   # 每次新建一个 Task（兼容旧 schedule）
CONTINUE_TASK = "continue_task"  # 始终续跑同一个 Task / QCA 会话
QCA_DEPLOYMENT = "qca_deployment"
LOCAL_LEGACY = "local_legacy"
DEFAULT_TIMEZONE = "Asia/Shanghai"

_WD = ["一", "二", "三", "四", "五", "六", "日"]


@dataclass
class Schedule:
    id: str
    project_id: str
    goal: str
    kind: str = INTERVAL
    minutes: int = 60            # interval：间隔分钟
    at: str = "09:00"           # daily/weekly：HH:MM
    weekday: int = 0            # weekly：0=周一 … 6=周日
    enabled: bool = True
    created_at: str = ""
    last_run: str = ""
    next_run: str = ""
    qca_model: str = ""          # QCA 执行模型（每次触发建的任务沿用；空=默认）
    run_mode: str = NEW_TASK
    target_artifact: str = ""    # 项目内相对路径；continue_task 必填
    anchor_task_id: str = ""     # continue_task 首次触发后固定
    last_task_id: str = ""
    runs: list = field(default_factory=list)
    provider: str = QCA_DEPLOYMENT
    deployment_id: str = ""
    timezone: str = DEFAULT_TIMEZONE
    cloud_status: str = ""
    sync_error: str = ""
    last_cloud_sync: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id, "project_id": self.project_id, "goal": self.goal,
            "kind": self.kind, "minutes": self.minutes, "at": self.at, "weekday": self.weekday,
            "enabled": self.enabled, "created_at": self.created_at,
            "last_run": self.last_run, "next_run": self.next_run,
            "qca_model": self.qca_model,
            "run_mode": self.run_mode, "target_artifact": self.target_artifact,
            "anchor_task_id": self.anchor_task_id, "last_task_id": self.last_task_id,
            "runs": list(self.runs),
            "provider": self.provider, "deployment_id": self.deployment_id,
            "timezone": self.timezone, "cloud_status": self.cloud_status,
            "sync_error": self.sync_error, "last_cloud_sync": self.last_cloud_sync,
            "summary": describe(self),
        }

    @staticmethod
    def from_dict(d: dict) -> "Schedule":
        return Schedule(
            id=d["id"], project_id=d["project_id"], goal=d.get("goal", ""),
            kind=d.get("kind", INTERVAL), minutes=int(d.get("minutes", 60)),
            at=d.get("at", "09:00"), weekday=int(d.get("weekday", 0)),
            enabled=bool(d.get("enabled", True)), created_at=d.get("created_at", ""),
            last_run=d.get("last_run", ""), next_run=d.get("next_run", ""),
            qca_model=d.get("qca_model", "") or "",
            run_mode=d.get("run_mode", NEW_TASK) or NEW_TASK,
            target_artifact=d.get("target_artifact", "") or "",
            anchor_task_id=d.get("anchor_task_id", "") or "",
            last_task_id=d.get("last_task_id", "") or "",
            runs=list(d.get("runs") or []),
            # 没有 provider 的都是迁移前由本机 tick 驱动的历史计划。
            provider=d.get("provider", LOCAL_LEGACY) or LOCAL_LEGACY,
            deployment_id=d.get("deployment_id", "") or "",
            timezone=d.get("timezone", DEFAULT_TIMEZONE) or DEFAULT_TIMEZONE,
            cloud_status=d.get("cloud_status", "") or "",
            sync_error=d.get("sync_error", "") or "",
            last_cloud_sync=d.get("last_cloud_sync", "") or "")


def cron_expression(sched: Schedule) -> str:
    """把现有三种产品周期转换为 QCA 的标准 5-field cron。

    标准 cron 无法精确表达任意“每 N 分钟”（例如 90 分钟），所以只接受能在
    一小时或一天边界内均匀切分的间隔，避免 UI 承诺与云端实际触发漂移。
    """
    if sched.kind == DAILY:
        h, m = _hm(sched.at)
        return f"{m} {h} * * *"
    if sched.kind == WEEKLY:
        h, m = _hm(sched.at)
        # Python: Mon=0..Sun=6；cron: Sun=0, Mon=1..Sat=6。
        cron_wd = (max(0, min(6, int(sched.weekday))) + 1) % 7
        return f"{m} {h} * * {cron_wd}"
    n = max(1, int(sched.minutes))
    if n < 60 and 60 % n == 0:
        return f"*/{n} * * * *"
    if n == 60:
        return "0 * * * *"
    if n % 60 == 0:
        hours = n // 60
        if hours < 24 and 24 % hours == 0:
            return f"0 */{hours} * * *"
        if hours == 24:
            return "0 0 * * *"
    raise ValueError("云端定时的间隔需均匀切分一小时或一天（如 15/30 分钟、1/2/6/12/24 小时）")


def _hm(at: str) -> tuple:
    try:
        h, m = at.split(":")
        h, m = int(h), int(m)
    except Exception:  # noqa: BLE001
        h, m = 9, 0
    return max(0, min(23, h)), max(0, min(59, m))


def next_run(sched: Schedule, after: datetime) -> datetime:
    """严格晚于 after 的下一次触发时间（本地 naive datetime）。"""
    if sched.kind == INTERVAL:
        step = max(1, int(sched.minutes))
        return after + timedelta(minutes=step)
    h, m = _hm(sched.at)
    cand = after.replace(hour=h, minute=m, second=0, microsecond=0)
    if sched.kind == DAILY:
        if cand <= after:
            cand += timedelta(days=1)
        return cand
    if sched.kind == WEEKLY:
        wd = max(0, min(6, int(sched.weekday)))
        delta = (wd - cand.weekday()) % 7
        cand += timedelta(days=delta)
        if cand <= after:
            cand += timedelta(days=7)
        return cand
    return after + timedelta(minutes=60)


def describe(sched: Schedule) -> str:
    """人话描述（给前端/Oopz 用）。"""
    if sched.kind == INTERVAL:
        n = max(1, int(sched.minutes))
        if n % 1440 == 0:
            return f"每 {n // 1440} 天"
        if n % 60 == 0:
            return f"每 {n // 60} 小时"
        return f"每 {n} 分钟"
    if sched.kind == DAILY:
        return f"每天 {sched.at}"
    if sched.kind == WEEKLY:
        return f"每周{_WD[max(0, min(6, int(sched.weekday)))]} {sched.at}"
    return "周期未知"


def validate(kind: str, minutes: int, at: str, weekday: int) -> Optional[str]:
    """返回错误信息（None 表示通过）。"""
    if kind not in (INTERVAL, DAILY, WEEKLY):
        return "未知的周期类型"
    if kind == INTERVAL and int(minutes) < 1:
        return "间隔至少 1 分钟"
    if kind in (DAILY, WEEKLY):
        try:
            h, m = at.split(":"); int(h); int(m)
        except Exception:  # noqa: BLE001
            return "时间格式应为 HH:MM"
    if kind == WEEKLY and not (0 <= int(weekday) <= 6):
        return "星期应在 0–6"
    if kind == INTERVAL:
        try:
            cron_expression(Schedule("validate", "validate", "validate", kind=kind, minutes=minutes))
        except ValueError as exc:
            return str(exc)
    return None


def validate_outcome(run_mode: str, target_artifact: str) -> Optional[str]:
    """校验周期成果语义；目标路径始终限制在项目目录内。"""
    if run_mode not in (NEW_TASK, CONTINUE_TASK):
        return "运行方式应为 new_task 或 continue_task"
    target = (target_artifact or "").strip()
    if run_mode == CONTINUE_TASK and not target:
        return "持续维护模式需要填写目标交付物路径"
    if not target:
        return None
    if "\\" in target:
        return "目标交付物请使用项目内相对路径"
    path = PurePosixPath(target)
    if target in (".", "..") or path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        return "目标交付物请使用项目内相对路径，不能包含 .."
    return None
