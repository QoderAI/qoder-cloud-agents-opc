"""事件溯源存储（ADR-009：SQLite；ADR-004：Event Log 是事实来源）。

两张表：
  events  —— append-only，**事实来源**；每条领域事件不可变。
  tasks   —— 由事件投影（projection）出的当前态，可随时 rebuild 重放重建。

仓储层抽象（ADR-009 升级触发点）：对外只暴露方法，不散落裸 SQL；
将来换 Postgres 只改本文件实现。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import List, Optional

from app.domain.events import Event, EventType
from app.domain.task import Task, TaskStatus, VisibleBucket, bucket_of


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id  TEXT    NOT NULL,
    seq      INTEGER NOT NULL,
    type     TEXT    NOT NULL,
    payload  TEXT    NOT NULL,
    ts       TEXT    NOT NULL,
    UNIQUE(task_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id, seq);

CREATE TABLE IF NOT EXISTS tasks (
    id              TEXT PRIMARY KEY,
    workspace_id    TEXT NOT NULL,
    goal            TEXT NOT NULL,
    title           TEXT NOT NULL,
    status          TEXT NOT NULL,
    priority        TEXT NOT NULL,
    acceptance      TEXT,
    context_json    TEXT NOT NULL DEFAULT '[]',
    due_at          TEXT,
    parent_task_id  TEXT,
    project_id      TEXT,
    schedule_id     TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id           TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    name         TEXT NOT NULL,
    goal         TEXT NOT NULL DEFAULT '',
    archived     INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
"""


class EventStore:
    def __init__(self, db_path: str = ":memory:"):
        # check_same_thread=False：允许 asyncio 线程池/多线程访问；写操作加锁串行化。
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._db.executescript(_SCHEMA)
        self._migrate()
        self._db.commit()

    def _migrate(self) -> None:
        """轻量迁移：旧库的 tasks 表可能缺 project_id，按需补列（向后兼容）。"""
        cols = [r[1] for r in self._db.execute("PRAGMA table_info(tasks)").fetchall()]
        if "project_id" not in cols:
            self._db.execute("ALTER TABLE tasks ADD COLUMN project_id TEXT")
        self._db.execute("CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id)")

    # —— 写入 ——
    def append_event(self, task_id: str, type: str, payload: Optional[dict] = None,
                     ts: Optional[str] = None) -> Event:
        """追加一条不可变领域事件，并更新投影。返回落库后的 Event。"""
        payload = payload or {}
        ts = ts or _utcnow()
        with self._lock:
            cur = self._db.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM events WHERE task_id = ?", (task_id,))
            seq = int(cur.fetchone()["m"]) + 1
            cur = self._db.execute(
                "INSERT INTO events(task_id, seq, type, payload, ts) VALUES(?,?,?,?,?)",
                (task_id, seq, type, json.dumps(payload, ensure_ascii=False), ts),
            )
            ev = Event(task_id=task_id, type=type, payload=payload, seq=seq, ts=ts, id=cur.lastrowid)
            self._project(ev)
            self._db.commit()
            return ev

    def _project(self, ev: Event) -> None:
        """把事件应用到 tasks 投影表（仅状态相关事件改变投影）。"""
        if ev.type == EventType.TASK_CREATED:
            p = ev.payload
            self._db.execute(
                """INSERT OR REPLACE INTO tasks
                   (id, workspace_id, goal, title, status, priority, acceptance,
                    context_json, due_at, parent_task_id, project_id, schedule_id,
                    created_at, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (ev.task_id, p["workspace_id"], p["goal"], p.get("title", ""),
                 TaskStatus.DRAFT.value, p.get("priority", "normal"), p.get("acceptance"),
                 json.dumps(p.get("context", []), ensure_ascii=False),
                 p.get("due_at"), p.get("parent_task_id"), p.get("project_id"), p.get("schedule_id"),
                 ev.ts, ev.ts),
            )
        elif ev.type == EventType.STATUS_CHANGED:
            self._db.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                (ev.payload["to"], ev.ts, ev.task_id),
            )
        elif ev.type == EventType.PRIORITY_CHANGED:
            self._db.execute(
                "UPDATE tasks SET priority = ?, updated_at = ? WHERE id = ?",
                (ev.payload["priority"], ev.ts, ev.task_id),
            )
        else:
            # 非状态事件也刷新 updated_at（活跃度），但不改 status
            self._db.execute("UPDATE tasks SET updated_at = ? WHERE id = ?", (ev.ts, ev.task_id))

    # —— 读取（也加锁：dispatch 在后台线程写，SSE 在另一线程读，串行化保证 sqlite 线程安全）——
    def get_events(self, task_id: str, after_seq: int = 0) -> List[Event]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM events WHERE task_id = ? AND seq > ? ORDER BY seq",
                (task_id, after_seq),
            ).fetchall()
        return [self._row_to_event(r) for r in rows]

    def get_task(self, task_id: str) -> Optional[Task]:
        with self._lock:
            r = self._db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row_to_task(r) if r else None

    def list_tasks(self, workspace_id: str,
                   buckets: Optional[List[VisibleBucket]] = None) -> List[Task]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM tasks WHERE workspace_id = ? ORDER BY updated_at DESC", (workspace_id,)
            ).fetchall()
        tasks = [self._row_to_task(r) for r in rows]
        if buckets:
            allowed = set(buckets)
            tasks = [t for t in tasks if bucket_of(t.status) in allowed]
        return tasks

    # —— 项目（ADR-017）——
    def create_project(self, project) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO projects(id, workspace_id, name, goal, archived, created_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (project.id, project.workspace_id, project.name, project.goal,
                 1 if project.archived else 0, project.created_at, project.updated_at),
            )
            self._db.commit()

    def get_project(self, project_id: str):
        from app.domain.project import Project
        with self._lock:
            r = self._db.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if not r:
            return None
        return Project(id=r["id"], workspace_id=r["workspace_id"], name=r["name"], goal=r["goal"],
                       archived=bool(r["archived"]), created_at=r["created_at"], updated_at=r["updated_at"])

    def list_projects(self, workspace_id: str) -> List:
        from app.domain.project import Project
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM projects WHERE workspace_id=? AND archived=0 ORDER BY created_at", (workspace_id,)
            ).fetchall()
        return [Project(id=r["id"], workspace_id=r["workspace_id"], name=r["name"], goal=r["goal"],
                        archived=bool(r["archived"]), created_at=r["created_at"], updated_at=r["updated_at"])
                for r in rows]

    def tasks_of_project(self, project_id: str) -> List[Task]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM tasks WHERE project_id=? ORDER BY updated_at DESC", (project_id,)
            ).fetchall()
        return [self._row_to_task(r) for r in rows]

    def set_task_project(self, task_id: str, project_id: str) -> None:
        with self._lock:
            self._db.execute("UPDATE tasks SET project_id=? WHERE id=?", (project_id, task_id))
            self._db.commit()

    def rebuild_task(self, task_id: str) -> Optional[Task]:
        """从事件重放重建投影（验证事实来源一致性 / 灾后恢复）。"""
        events = self.get_events(task_id)
        if not events:
            return None
        status = TaskStatus.DRAFT
        for ev in events:
            if ev.type == EventType.STATUS_CHANGED:
                status = TaskStatus(ev.payload["to"])
        task = self.get_task(task_id)
        return task if task and task.status == status else self._with_status(task, status)

    # —— 辅助 ——
    @staticmethod
    def _row_to_event(r: sqlite3.Row) -> Event:
        return Event(task_id=r["task_id"], type=r["type"], payload=json.loads(r["payload"]),
                     seq=r["seq"], ts=r["ts"], id=r["id"])

    @staticmethod
    def _row_to_task(r: sqlite3.Row) -> Task:
        return Task(
            id=r["id"], workspace_id=r["workspace_id"], goal=r["goal"], title=r["title"],
            status=TaskStatus(r["status"]), priority=r["priority"], acceptance=r["acceptance"],
            context=json.loads(r["context_json"]),
            due_at=r["due_at"], parent_task_id=r["parent_task_id"], project_id=r["project_id"],
            schedule_id=r["schedule_id"], created_at=r["created_at"], updated_at=r["updated_at"],
        )

    @staticmethod
    def _with_status(task: Optional[Task], status: TaskStatus) -> Optional[Task]:
        if task is None:
            return None
        task.status = status
        return task

    def close(self) -> None:
        self._db.close()
