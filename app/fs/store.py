"""文件系统存储（新架构核心，ADR-019）：项目=git 仓库/文件夹，任务=项目里的子集，状态全落盘。

布局：
  <root>/                          工作区根目录
    .operra/index.json             {projects:{id:slug}, tasks:{id:project_id}}
    <slug>/                        一个项目 = 一个 git 仓库
      .git/
      .operra/
        project.json               项目元信息（事实来源）
        spec.agent.md              项目的 agent spec / 上下文
        tasks/<task_id>/
          task.json                任务投影（由 events 派生）
          events.jsonl             append-only 事件日志（进度/状态）
          conversation.jsonl       任务对话历史（预留）
          artifacts/               产物文件
      <真实工作产物：代码/素材/文件…>

接口与原 EventStore/ProjectStore 兼容（append_event/get_task/get_events/list_tasks +
项目 CRUD），所以 TaskService/ProjectService 几乎不用改。状态同步到云 = git push remote。
"""
from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from app.domain.project import Project
from app.domain.task import Task, TaskStatus, VisibleBucket, bucket_of
from app.domain.events import Event, EventType
from app.log import get_logger

log = get_logger("fs.store")
_PORTABLE_PROJECT = ".operra-project.json"


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _chmod_private(path: Path, mode: int) -> None:
    """收敛机器态权限；不跟随仓库中可能存在的符号链接。"""
    if path.is_symlink():
        return
    try:
        path.chmod(mode)
    except OSError:
        pass


def _secure_meta_tree(meta: Path) -> None:
    """把项目内 `.operra` 迁移为仅当前用户可读写的机器态目录。"""
    if not meta.exists() or meta.is_symlink():
        return
    _chmod_private(meta, 0o700)
    try:
        children = list(meta.rglob("*"))
    except OSError:
        return
    for child in children:
        if child.is_symlink():
            continue
        if child.is_dir():
            _chmod_private(child, 0o700)
        elif child.is_file():
            _chmod_private(child, 0o600)


def _slugify(name: str) -> str:
    s = re.sub(r"[^\w一-鿿-]+", "-", (name or "").strip()).strip("-")
    return s[:48] or "project"


class FsStore:
    def __init__(self, root: str):
        self.root = Path(root).expanduser()
        self.root.mkdir(parents=True, exist_ok=True)
        self._meta = self.root / ".operra"
        self._meta.mkdir(exist_ok=True)
        try:
            self._meta.chmod(0o700)
        except OSError:
            pass
        self._index_path = self._meta / "index.json"
        self._trash_dir = self._meta / "trash"
        self._trash_index_path = self._trash_dir / "index.json"
        self._lock = threading.RLock()
        # 项目文件树修订号（内存态）：本地目录变更时 +1，任务 SSE 推 project.files_changed
        self._files_rev: dict = {}
        self._files_reason: dict = {}
        self.repair_index()

    # ———————————— 索引 ————————————
    def _index(self) -> dict:
        if self._index_path.exists():
            try:
                data = json.loads(self._index_path.read_text())
                if isinstance(data.get("projects"), dict) and isinstance(data.get("tasks"), dict):
                    return data
            except (OSError, json.JSONDecodeError):
                log.warning("workspace index unreadable; rebuilding from repositories")
        return {"projects": {}, "tasks": {}}

    def _save_index(self, idx: dict) -> None:
        # Readers may run in another request thread or FsStore instance.  A
        # direct write exposes a partially-written JSON file and can trigger a
        # destructive-looking repair while the writer is still active.
        tmp = self._index_path.with_name(
            f".{self._index_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
        os.replace(tmp, self._index_path)

    def _trash_index(self) -> dict:
        if not self._trash_index_path.exists():
            return {"items": {}}
        try:
            data = json.loads(self._trash_index_path.read_text(encoding="utf-8"))
            return data if isinstance(data.get("items"), dict) else {"items": {}}
        except (OSError, json.JSONDecodeError):
            log.warning("trash index unreadable: %s", self._trash_index_path)
            return {"items": {}}

    def _save_trash_index(self, index: dict) -> None:
        self._trash_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._trash_dir.chmod(0o700)
        except OSError:
            pass
        tmp = self._trash_index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
        os.replace(tmp, self._trash_index_path)

    @staticmethod
    def _portable_manifest(pdir: Path) -> dict:
        path = pdir / _PORTABLE_PROJECT
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    @staticmethod
    def _ensure_portable_manifest(pdir: Path, project: Project) -> None:
        """仓库内的非敏感可移植身份；clone 后无需本机 index 也能重建项目。"""
        path = pdir / _PORTABLE_PROJECT
        if path.exists():
            return
        path.write_text(json.dumps({
            "schema_version": 1,
            "project_key": uuid.uuid4().hex,
            "name": project.name,
            "goal": project.goal,
            "created_at": project.created_at or _utcnow(),
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _project_id_from_key(key: str) -> str:
        return "proj_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]

    def _materialize_portable_project(self, pdir: Path) -> None:
        """clone 只有仓库正文时，重建本机 project/task 投影；原始 Trace 不伪造。"""
        manifest = self._portable_manifest(pdir)
        machine = pdir / ".operra" / "project.json"
        machine_valid = False
        if machine.exists():
            try:
                current = json.loads(machine.read_text(encoding="utf-8"))
                machine_valid = isinstance(current, dict) and bool(current.get("id"))
            except (OSError, json.JSONDecodeError):
                pass
        if manifest and not machine_valid:
            if machine.exists():
                try:
                    os.replace(machine, machine.with_name(
                        machine.name + ".corrupt-" + uuid.uuid4().hex[:8]))
                except OSError:
                    pass
            key = str(manifest.get("project_key") or pdir.name)
            pid = self._project_id_from_key(key)
            meta = machine.parent
            (meta / "tasks").mkdir(parents=True, exist_ok=True)
            data = {"id": pid, "name": manifest.get("name") or pdir.name,
                    "goal": manifest.get("goal") or "", "slug": pdir.name,
                    "archived": False, "system": False,
                    "created_at": manifest.get("created_at") or _utcnow(), "updated_at": _utcnow(),
                    "reconstructed_from": _PORTABLE_PROJECT}
            machine.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        if not machine.exists():
            return
        try:
            project = json.loads(machine.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        pid = project.get("id")
        if not pid:
            return
        # 仓库正文只保留人话 brief；重建足以展示历史、目标与最终结果的本机投影。
        for brief in sorted((pdir / "tasks").glob("*/brief.md")) if (pdir / "tasks").is_dir() else []:
            tid = brief.parent.name
            tdir = pdir / ".operra" / "tasks" / tid
            task_projection = tdir / "task.json"
            if task_projection.exists():
                if self._read_task_json(tdir, retries=1):
                    continue
                try:
                    os.replace(task_projection, task_projection.with_name(
                        task_projection.name + ".corrupt-" + uuid.uuid4().hex[:8]))
                except OSError:
                    continue
            try:
                text = brief.read_text(encoding="utf-8")
            except OSError:
                continue
            title_m = re.search(r"^#\s+任务摘要\s*·\s*(.+)$", text, re.MULTILINE)
            goal_m = re.search(r"^-\s*\*\*目标\*\*：(.+)$", text, re.MULTILINE)
            status_m = re.search(r"^-\s*\*\*状态\*\*：([a-z_]+)", text, re.MULTILINE)
            result_m = re.search(r"^##\s+结果\s*\n([\s\S]*)", text, re.MULTILINE)
            title = title_m.group(1).strip() if title_m else tid
            goal = goal_m.group(1).strip() if goal_m else title
            try:
                status = TaskStatus(status_m.group(1)) if status_m else TaskStatus.REVIEW
            except ValueError:
                status = TaskStatus.REVIEW
            ts = datetime.fromtimestamp(brief.stat().st_mtime, timezone.utc).isoformat()
            tdir.mkdir(parents=True, exist_ok=True)
            (tdir / "artifacts").mkdir(exist_ok=True)
            task_json = _initial_task_json(tid, {"workspace_id": "ws_default", "goal": goal,
                                                  "title": title, "project_id": pid}, ts)
            task_json.update({"status": status.value, "updated_at": ts, "seen_at": ts,
                              "reconstructed_from": "tasks/*/brief.md"})
            self._write_task_json(tdir, task_json)
            events = [
                {"seq": 1, "type": EventType.TASK_CREATED,
                 "payload": {"workspace_id": "ws_default", "goal": goal, "title": title,
                             "project_id": pid}, "ts": ts},
                {"seq": 2, "type": EventType.STATUS_CHANGED,
                 "payload": {"from": TaskStatus.DRAFT.value, "to": status.value,
                             "reason": "从仓库任务摘要重建"}, "ts": ts},
            ]
            result = result_m.group(1).strip() if result_m else ""
            if result and result != "（无摘要）":
                events.append({"seq": 3, "type": EventType.ACTIVITY,
                               "payload": {"text": result, "deliverable": True,
                                           "reconstructed": True}, "ts": ts})
            (tdir / "events.jsonl").write_text(
                "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events), encoding="utf-8")

    def repair_index(self) -> dict:
        """以项目目录为真重建全局索引；可安全重复运行，不扫描回收站。"""
        with self._lock:
            rebuilt = {"projects": {}, "tasks": {}}
            conflicts = []
            for child in sorted(self.root.iterdir()):
                if not child.is_dir() or child.name == ".operra":
                    continue
                self._materialize_portable_project(child)
                # 兼容旧工作区：启动时一次性收敛机器态目录及文件权限。
                _secure_meta_tree(child / ".operra")
                project = self._read_project(child)
                if not project:
                    continue
                if project.id in rebuilt["projects"]:
                    conflicts.append({"type": "project", "id": project.id, "path": child.name})
                    continue
                rebuilt["projects"][project.id] = child.name
                if project.system and "workspace" not in rebuilt:
                    rebuilt["workspace"] = project.id
                tasks_dir = child / ".operra" / "tasks"
                for task_dir in sorted(tasks_dir.iterdir()) if tasks_dir.is_dir() else []:
                    task_json = self._read_task_json(task_dir, retries=1)
                    tid = task_json.get("id") if task_json else None
                    if not tid:
                        continue
                    if tid in rebuilt["tasks"]:
                        conflicts.append({"type": "task", "id": tid, "path": str(task_dir)})
                        continue
                    rebuilt["tasks"][tid] = project.id
            current = self._index()
            if rebuilt != current:
                self._save_index(rebuilt)
                log.info("workspace index rebuilt: %d project(s), %d task(s)",
                         len(rebuilt["projects"]), len(rebuilt["tasks"]))
            return {"projects": len(rebuilt["projects"]), "tasks": len(rebuilt["tasks"]),
                    "conflicts": conflicts}

    # ———————————— 项目（=git 仓库/文件夹）————————————
    def create_project(self, project: Project) -> Project:
        with self._lock:
            idx = self._index()
            slug = _slugify(project.name)
            taken = set(idx["projects"].values())
            base, n = slug, 2
            while slug in taken:
                slug = f"{base}-{n}"; n += 1
            pdir = self.root / slug
            (pdir / ".operra" / "tasks").mkdir(parents=True, exist_ok=True)
            _chmod_private(pdir / ".operra", 0o700)
            _chmod_private(pdir / ".operra" / "tasks", 0o700)
            self._git_init(pdir)
            data = {"id": project.id, "name": project.name, "goal": project.goal,
                    "slug": slug, "archived": project.archived, "system": project.system,
                    "created_at": project.created_at or _utcnow(),
                    "updated_at": project.updated_at or _utcnow()}
            machine = pdir / ".operra" / "project.json"
            machine.write_text(json.dumps(data, ensure_ascii=False, indent=2))
            _chmod_private(machine, 0o600)
            self._ensure_portable_manifest(pdir, project)
            # 文件系统化：AGENTS.md（入口索引）+ SPEC.md + JOURNAL.md + MEMORY.md 放在**项目根**
            # （一等公民），新会话的 agent 一进来先读 AGENTS.md 就知道全貌（ADR-108/110 file-system-base）
            (pdir / "AGENTS.md").write_text(_default_agents(project))
            (pdir / "SPEC.md").write_text(_default_spec(project))
            (pdir / "INDEX.md").write_text(_default_index(project))
            (pdir / "JOURNAL.md").write_text(_default_journal(project))
            (pdir / "MEMORY.md").write_text(_default_memory(project))
            idx["projects"][project.id] = slug
            self._save_index(idx)
            project.created_at = data["created_at"]; project.updated_at = data["updated_at"]
            return project

    def _git_init(self, pdir: Path) -> None:
        if (pdir / ".git").exists():
            return
        try:
            subprocess.run(["git", "init", "-q"], cwd=str(pdir), capture_output=True, timeout=15)
        except Exception:
            pass  # git 不可用则退化为普通文件夹

    def _project_dir(self, project_id: str) -> Optional[Path]:
        slug = self._index()["projects"].get(project_id)
        return (self.root / slug) if slug else None

    def get_project(self, project_id: str) -> Optional[Project]:
        pdir = self._project_dir(project_id)
        if not pdir:
            return None
        return self._read_project(pdir)

    @staticmethod
    def _read_project(pdir: Path) -> Optional[Project]:
        f = pdir / ".operra" / "project.json"
        if not f.exists():
            return None
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            return Project(id=d["id"], workspace_id="ws", name=d["name"], goal=d.get("goal", ""),
                           archived=d.get("archived", False), system=d.get("system", False),
                           created_at=d.get("created_at", ""), updated_at=d.get("updated_at", ""))
        except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
            log.warning("project metadata unreadable: %s (%s)", f, exc)
            return None

    def list_projects(self, workspace_id: str = "ws") -> List[Project]:
        out = []
        for child in sorted(self.root.iterdir()):
            if child.is_dir() and (child / ".operra" / "project.json").exists():
                p = self._read_project(child)
                if p and not p.archived and not p.system:   # 隐藏 system（工作区级）项目，不上首页
                    out.append(p)
        return out

    def get_or_create_workspace(self, workspace_id: str = "ws") -> str:
        """工作区级隐藏项目（存文件历史/记忆/偏好等）。get-or-create，返回 project id；不上首页。"""
        with self._lock:
            idx = self._index()
            wid = idx.get("workspace")
            if wid and self._project_dir(wid):
                return wid
        p = Project(id="proj_" + uuid.uuid4().hex[:10], workspace_id=workspace_id,
                    name="工作台", goal="工作区级：文件历史、记忆、偏好、习惯", system=True)
        self.create_project(p)
        with self._lock:
            idx = self._index(); idx["workspace"] = p.id; self._save_index(idx)
        return p.id

    def project_dir(self, project_id: str) -> Optional[str]:
        d = self._project_dir(project_id)
        return str(d) if d else None

    def bump_files_revision(self, project_id: str, reason: str = "") -> int:
        """本地项目目录有变（同步/上传等）时递增修订号，供任务 SSE 通知前端刷新文件树。"""
        with self._lock:
            n = self._files_rev.get(project_id, 0) + 1
            self._files_rev[project_id] = n
            if reason:
                self._files_reason[project_id] = reason
            return n

    def files_revision(self, project_id: str) -> tuple:
        """(修订号, 最近一次变更原因)。"""
        with self._lock:
            return self._files_rev.get(project_id, 0), self._files_reason.get(project_id, "")

    def trash_project(self, project_id: str) -> Optional[dict]:
        """把项目完整移入工作区回收站；远端仓库与 SQLite 项目资源都不动。"""
        with self._lock:
            idx = self._index()
            slug = idx["projects"].get(project_id)
            if slug is None:
                return None
            pdir = self.root / slug
            project = self._read_project(pdir)
            trash_id = "trash_" + uuid.uuid4().hex[:12]
            rel = Path(".operra") / "trash" / "projects" / f"{trash_id}-{slug}"
            target = self.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(pdir), str(target))
            idx["projects"].pop(project_id, None)
            task_ids = []
            for tid, pid in list(idx["tasks"].items()):   # 一并清掉该项目所有任务的索引项
                if pid == project_id:
                    idx["tasks"].pop(tid, None)
                    task_ids.append(tid)
            try:
                self._save_index(idx)
                trash = self._trash_index()
                item = {"id": trash_id, "type": "project", "project_id": project_id,
                        "name": project.name if project else slug, "slug": slug,
                        "task_ids": task_ids, "path": str(rel), "deleted_at": _utcnow()}
                trash["items"][trash_id] = item
                self._save_trash_index(trash)
                return item
            except Exception:
                if target.exists() and not pdir.exists():
                    shutil.move(str(target), str(pdir))
                raise

    def trash_task(self, task_id: str) -> Optional[dict]:
        """把任务事件、投影和产物完整移入回收站。"""
        with self._lock:
            tdir = self._task_dir(task_id)
            idx = self._index()
            project_id = idx["tasks"].get(task_id)
            if not project_id or not tdir or not tdir.exists():
                return None
            task = self.get_task(task_id)
            trash_id = "trash_" + uuid.uuid4().hex[:12]
            rel = Path(".operra") / "trash" / "tasks" / f"{trash_id}-{task_id}"
            target = self.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(tdir), str(target))
            idx["tasks"].pop(task_id, None)
            try:
                self._save_index(idx)
                trash = self._trash_index()
                item = {"id": trash_id, "type": "task", "task_id": task_id,
                        "project_id": project_id,
                        "name": (task.title or task.goal) if task else task_id,
                        "path": str(rel), "deleted_at": _utcnow()}
                trash["items"][trash_id] = item
                self._save_trash_index(trash)
                return item
            except Exception:
                if target.exists() and not tdir.exists():
                    shutil.move(str(target), str(tdir))
                raise

    def list_trash(self) -> List[dict]:
        items = list(self._trash_index()["items"].values())
        items.sort(key=lambda item: item.get("deleted_at", ""), reverse=True)
        return items

    def restore_trash(self, trash_id: str) -> Optional[dict]:
        """原位恢复项目/任务；目标已被占用时拒绝，避免覆盖后来创建的数据。"""
        with self._lock:
            trash = self._trash_index()
            item = trash["items"].get(trash_id)
            if not item:
                return None
            source = self.root / item["path"]
            if not source.exists():
                raise FileNotFoundError("回收站内容已丢失，无法恢复")
            idx = self._index()
            if item["type"] == "project":
                pid = item["project_id"]
                if pid in idx["projects"]:
                    raise FileExistsError("同一项目已经存在")
                slug = item["slug"]
                target = self.root / slug
                if target.exists() or slug in idx["projects"].values():
                    raise FileExistsError("原项目路径已被占用，请先处理同名项目")
                shutil.move(str(source), str(target))
                _secure_meta_tree(target / ".operra")
                idx["projects"][pid] = slug
                for tid in item.get("task_ids", []):
                    if (target / ".operra" / "tasks" / tid / "task.json").exists():
                        idx["tasks"][tid] = pid
                restored = {"type": "project", "project_id": pid, "name": item.get("name", "")}
            elif item["type"] == "task":
                tid, pid = item["task_id"], item["project_id"]
                pdir = self._project_dir(pid)
                if not pdir:
                    raise FileNotFoundError("任务所属项目不存在，请先恢复项目")
                target = pdir / ".operra" / "tasks" / tid
                if tid in idx["tasks"] or target.exists():
                    raise FileExistsError("同一任务已经存在")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source), str(target))
                _secure_meta_tree(pdir / ".operra")
                idx["tasks"][tid] = pid
                restored = {"type": "task", "task_id": tid, "project_id": pid,
                            "name": item.get("name", "")}
            else:
                raise ValueError("未知回收站条目")
            self._save_index(idx)
            trash["items"].pop(trash_id, None)
            self._save_trash_index(trash)
            return restored

    def purge_project(self, project_id: str) -> bool:
        """只供创建事务回滚：硬删除尚未对用户可见的新项目。"""
        with self._lock:
            idx = self._index()
            slug = idx["projects"].pop(project_id, None)
            if slug is None:
                return False
            for tid, pid in list(idx["tasks"].items()):
                if pid == project_id:
                    idx["tasks"].pop(tid, None)
            self._save_index(idx)
            shutil.rmtree(self.root / slug, ignore_errors=True)
            return True

    def delete_project(self, project_id: str) -> bool:
        """兼容旧调用：用户删除均进入回收站。事务回滚必须调用 purge_project。"""
        return bool(self.trash_project(project_id))

    def delete_task(self, task_id: str) -> bool:
        """兼容旧调用：用户删除均进入回收站。"""
        return bool(self.trash_task(task_id))

    # —— 定时任务（项目级）。ADR-108 file-system-base：迁入仓库正文 schedules/schedules.json
    # （认知资产入库，任何 agent clone 即可读）；旧位置 .operra/schedules.json 懒迁移。——
    def _sched_path(self, project_id: str):
        d = self._project_dir(project_id)
        if not d:
            return None
        new = d / "schedules" / "schedules.json"
        old = d / ".operra" / "schedules.json"
        if not new.exists() and old.exists():   # 一次性搬家（幂等：搬完旧文件即删）
            try:
                new.parent.mkdir(parents=True, exist_ok=True)
                new.write_text(old.read_text(encoding="utf-8"), encoding="utf-8")
                old.unlink()
            except OSError:
                return old   # 搬不动（磁盘/权限）→ 继续用旧位置，别丢数据
        return new

    def list_schedules(self, project_id: str) -> List[dict]:
        f = self._sched_path(project_id)
        if not f or not f.exists():
            return []
        try:
            return json.loads(f.read_text())
        except (json.JSONDecodeError, OSError):
            return []

    def _write_schedules(self, project_id: str, items: List[dict]) -> None:
        f = self._sched_path(project_id)
        if f:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(items, ensure_ascii=False, indent=2))

    def add_schedule(self, sched: dict) -> dict:
        with self._lock:
            sched = {**sched, "id": sched.get("id") or ("sch_" + uuid.uuid4().hex[:12])}
            items = self.list_schedules(sched["project_id"])
            items.append(sched)
            self._write_schedules(sched["project_id"], items)
        return sched

    def get_schedule(self, schedule_id: str) -> Optional[dict]:
        for s in self.all_schedules():
            if s.get("id") == schedule_id:
                return s
        return None

    def update_schedule(self, schedule_id: str, **fields) -> Optional[dict]:
        with self._lock:
            for p in self.list_projects():
                items = self.list_schedules(p.id)
                for i, s in enumerate(items):
                    if s.get("id") == schedule_id:
                        items[i] = {**s, **fields}
                        self._write_schedules(p.id, items)
                        return items[i]
        return None

    def delete_schedule(self, schedule_id: str) -> bool:
        with self._lock:
            for p in self.list_projects():
                items = self.list_schedules(p.id)
                kept = [s for s in items if s.get("id") != schedule_id]
                if len(kept) != len(items):
                    self._write_schedules(p.id, kept)
                    return True
        return False

    def all_schedules(self) -> List[dict]:
        out: List[dict] = []
        for p in self.list_projects():
            out += self.list_schedules(p.id)
        return out

    def ensure_scaffold(self, project_id: str) -> None:
        """绑定/adopt 之后保证 SPEC.md / JOURNAL.md 存在（FS 自描述原则，ADR-023）。"""
        pdir = self._project_dir(project_id)
        if not pdir:
            return
        p = self._read_project(pdir)
        if not p:
            return
        if not (pdir / "AGENTS.md").exists():
            (pdir / "AGENTS.md").write_text(_default_agents(p))
        if not (pdir / "SPEC.md").exists():
            (pdir / "SPEC.md").write_text(_default_spec(p))
        if not (pdir / "INDEX.md").exists():
            (pdir / "INDEX.md").write_text(_default_index(p))
        if not (pdir / "JOURNAL.md").exists():
            (pdir / "JOURNAL.md").write_text(_default_journal(p))
        if not (pdir / "MEMORY.md").exists():
            (pdir / "MEMORY.md").write_text(_default_memory(p))
        self._ensure_portable_manifest(pdir, p)

    def maintain_brain(self, project_id: str) -> dict:
        """JOURNAL 按月归档 + MEMORY 过长压实（file-system-base §6）。"""
        pdir = self._project_dir(project_id)
        if not pdir:
            return {"journal": False, "memory": False}
        from app.fs.maintenance import maintain_project_brain
        return maintain_project_brain(pdir)

    # —— 技能文件（ADR-108/110 file-system-base：技能正文的事实源=仓库 skills/<名>.md）——
    # 格式：可选 frontmatter（--- 包着 key: value，存 skill_id/qca_type 等引擎引用）+ 正文=playbook。
    # agent 直接往仓库放一个 skills/xx.md 也会被拾取为技能（无 frontmatter 则文件名即技能名）。
    def list_skill_files(self, project_id: str) -> List[dict]:
        pdir = self._project_dir(project_id)
        sdir = (pdir / "skills") if pdir else None
        if not sdir or not sdir.is_dir():
            return []
        out = []
        for f in sorted(sdir.glob("*.md")):
            try:
                meta, body = _parse_frontmatter(f.read_text(encoding="utf-8"))
            except OSError:
                continue
            item = {"name": meta.get("name") or f.stem, "instructions": body.strip()}
            for k in ("skill_id", "qca_type"):
                if meta.get(k):
                    item[k] = meta[k]
            out.append(item)
        return out

    def write_skill_file(self, project_id: str, name: str, instructions: str = "",
                         skill_id: str = "", qca_type: str = "") -> Optional[str]:
        pdir = self._project_dir(project_id)
        if not pdir:
            return None
        meta = [("name", name)] + ([("skill_id", skill_id)] if skill_id else []) \
            + ([("qca_type", qca_type)] if qca_type else [])
        text = "---\n" + "".join(f"{k}: {v}\n" for k, v in meta) + "---\n\n" + (instructions or "").rstrip() + "\n"
        with self._lock:
            sdir = pdir / "skills"
            sdir.mkdir(parents=True, exist_ok=True)
            f = sdir / (_slugify(name) + ".md")
            f.write_text(text, encoding="utf-8")
        return str(f)

    def delete_skill_file(self, project_id: str, name: str) -> bool:
        pdir = self._project_dir(project_id)
        if not pdir:
            return False
        with self._lock:
            for f in (pdir / "skills").glob("*.md") if (pdir / "skills").is_dir() else []:
                try:
                    meta, _ = _parse_frontmatter(f.read_text(encoding="utf-8"))
                except OSError:
                    continue
                if (meta.get("name") or f.stem) == name:
                    f.unlink()
                    return True
        return False

    def write_task_brief(self, task_id: str, text: str) -> None:
        """任务收尾时把人话摘要写进**仓库正文** tasks/<task_id>/brief.md（ADR-108：
        摘要入库、原始事件日志留 .operra——任何 agent clone 下来读 brief 即知任务始末）。"""
        pid = self._index()["tasks"].get(task_id)
        pdir = self._project_dir(pid) if pid else None
        if not pdir:
            return
        with self._lock:
            bdir = pdir / "tasks" / task_id
            bdir.mkdir(parents=True, exist_ok=True)
            (bdir / "brief.md").write_text(text, encoding="utf-8")

    def update_agents_status(self, project_id: str, status_line: str) -> None:
        """任务完成时更新 AGENTS.md 的「干到哪」段（标记对之间幂等替换；文件缺失则重建）。"""
        pdir = self._project_dir(project_id)
        if not pdir:
            return
        f = pdir / "AGENTS.md"
        with self._lock:
            if not f.exists():
                p = self._read_project(pdir)
                if not p:
                    return
                f.write_text(_default_agents(p))
            text = f.read_text(encoding="utf-8")
            i = text.find(AGENTS_STATUS_BEGIN)
            j = text.find(AGENTS_STATUS_END)
            if i < 0 or j < 0 or j < i:   # 标记被人删了 → 不硬改，追加到文件末尾
                f.write_text(text.rstrip() + "\n\n## 干到哪（自动更新）\n"
                             + AGENTS_STATUS_BEGIN + "\n" + status_line + "\n" + AGENTS_STATUS_END + "\n",
                             encoding="utf-8")
                return
            head = text[: i + len(AGENTS_STATUS_BEGIN)]
            tail = text[j:]
            f.write_text(head + "\n" + status_line + "\n" + tail, encoding="utf-8")

    def get_project_git(self, project_id: str) -> dict:
        """项目的 git 绑定：{remote, pat(项目级覆盖，可空)}。"""
        pdir = self._project_dir(project_id)
        if not pdir:
            return {}
        f = pdir / ".operra" / "project.json"
        d = json.loads(f.read_text()) if f.exists() else {}
        return {"remote": d.get("remote", ""), "pat": d.get("pat", ""),
                "sync_ok": d.get("sync_ok"), "sync_message": d.get("sync_message", ""),
                "sync_at": d.get("sync_at", "")}

    def set_project_sync_meta(self, project_id: str, *, ok: bool, message: str = "") -> None:
        """记录最近一次 Git 同步结果（展示在项目页，不进用户 git 仓库）。"""
        pdir = self._project_dir(project_id)
        if not pdir:
            return
        f = pdir / ".operra" / "project.json"
        d = json.loads(f.read_text()) if f.exists() else {}
        d["sync_ok"] = ok
        d["sync_message"] = (message or "")[:500]
        d["sync_at"] = _utcnow()
        f.write_text(json.dumps(d, ensure_ascii=False, indent=2))
        _chmod_private(f, 0o600)

    def set_project_git(self, project_id: str, remote: Optional[str] = None,
                        pat: Optional[str] = None) -> dict:
        pdir = self._project_dir(project_id)
        if not pdir:
            return {}
        f = pdir / ".operra" / "project.json"
        d = json.loads(f.read_text())
        if remote is not None:
            d["remote"] = remote.strip()
        if pat is not None:
            d["pat"] = pat.strip()
        d["updated_at"] = _utcnow()
        f.write_text(json.dumps(d, ensure_ascii=False, indent=2))
        _chmod_private(f, 0o600)
        return {"remote": d.get("remote", ""), "pat": d.get("pat", "")}

    def read_agents(self, project_id: str) -> str:
        pdir = self._project_dir(project_id)
        f = pdir / "AGENTS.md" if pdir else None
        return f.read_text(encoding="utf-8") if f and f.exists() else ""

    def read_index(self, project_id: str) -> str:
        pdir = self._project_dir(project_id)
        f = pdir / "INDEX.md" if pdir else None
        return f.read_text(encoding="utf-8") if f and f.exists() else ""

    def read_spec(self, project_id: str) -> str:
        pdir = self._project_dir(project_id)
        if not pdir:
            return ""
        root = pdir / "SPEC.md"
        if root.exists():
            return root.read_text()
        legacy = pdir / ".operra" / "spec.agent.md"   # 兼容旧布局
        return legacy.read_text() if legacy.exists() else ""

    def write_spec(self, project_id: str, text: str) -> None:
        pdir = self._project_dir(project_id)
        if pdir:
            (pdir / "SPEC.md").write_text(text)

    def read_journal(self, project_id: str, tail_chars: int = 2500) -> str:
        """项目日志（节选末尾），供新会话快速了解历史。"""
        pdir = self._project_dir(project_id)
        f = pdir / "JOURNAL.md" if pdir else None
        if not f or not f.exists():
            return ""
        txt = f.read_text()
        return txt if len(txt) <= tail_chars else "…（前略）\n" + txt[-tail_chars:]

    # —— Oopz 会话持久化（ADR-110 Phase C：服务端为真，浏览器 localStorage 降级为缓存）——
    # 对话是机器态 → 落 .operra/chat.json（不进 git）；工作台线程落隐藏 workspace 系统项目。
    def read_chat(self, project_id: str) -> List[dict]:
        pdir = self._project_dir(project_id)
        f = (pdir / ".operra" / "chat.json") if pdir else None
        if not f or not f.exists():
            return []
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            return []

    def write_chat(self, project_id: str, messages: List[dict]) -> bool:
        pdir = self._project_dir(project_id)
        if not pdir:
            return False
        with self._lock:
            f = pdir / ".operra" / "chat.json"
            f.parent.mkdir(parents=True, exist_ok=True)
            _chmod_private(f.parent, 0o700)
            f.write_text(json.dumps((messages or [])[-200:], ensure_ascii=False), encoding="utf-8")
            _chmod_private(f, 0o600)
        return True

    def read_memory(self, project_id: str) -> str:
        """长期记忆 MEMORY.md（file-system-base：记忆=仓库文件，ADR-110）。"""
        pdir = self._project_dir(project_id)
        f = pdir / "MEMORY.md" if pdir else None
        return f.read_text(encoding="utf-8") if f and f.exists() else ""

    def append_journal(self, project_id: str, entry: str) -> None:
        """任务完成后追加一条日志（系统保底，保证 log 一定被回写）。"""
        pdir = self._project_dir(project_id)
        if not pdir:
            return
        f = pdir / "JOURNAL.md"
        if not f.exists():
            p = self._read_project(pdir)
            f.write_text(_default_journal(p) if p else "# 项目日志（JOURNAL）\n")
        with f.open("a", encoding="utf-8") as fh:
            fh.write("\n" + entry.rstrip() + "\n")

    # ———————————— 任务（=项目里的子集，落盘）————————————
    def _task_dir(self, task_id: str) -> Optional[Path]:
        pid = self._index()["tasks"].get(task_id)
        pdir = self._project_dir(pid) if pid else None
        return (pdir / ".operra" / "tasks" / task_id) if pdir else None

    def append_event(self, task_id: str, type: str, payload: Optional[dict] = None,
                     ts: Optional[str] = None) -> Event:
        payload = payload or {}
        ts = ts or _utcnow()
        with self._lock:
            if type == EventType.TASK_CREATED:
                pid = payload.get("project_id")
                if not pid:
                    raise ValueError("任务必须属于一个项目（新架构：task = project 的子集）")
                pdir = self._project_dir(pid)
                if not pdir:
                    raise KeyError(f"项目不存在: {pid}")
                tdir = pdir / ".operra" / "tasks" / task_id
                (tdir / "artifacts").mkdir(parents=True, exist_ok=True)
                _chmod_private(tdir, 0o700)
                _chmod_private(tdir / "artifacts", 0o700)
                idx = self._index(); idx["tasks"][task_id] = pid; self._save_index(idx)
                self._write_task_json(tdir, _initial_task_json(task_id, payload, ts))
            tdir = self._task_dir(task_id)
            if not tdir:
                raise KeyError(f"任务不存在: {task_id}")
            ejl = tdir / "events.jsonl"
            # 只按真正的换行 \n 分记录、并固定 utf-8：切勿用 splitlines()——它会在
            # U+0085/U+2028 等 Unicode 行分隔符上误切（抓来的网页正文可能含这些字符），
            # 导致行数虚高、seq 错乱。读侧同理（get_events）。
            seq = (len([l for l in ejl.read_text(encoding="utf-8").split("\n") if l.strip()]) + 1) if ejl.exists() else 1
            ev = Event(task_id=task_id, type=type, payload=payload, seq=seq, ts=ts, id=seq)
            with (tdir / "events.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"seq": seq, "type": type, "payload": payload, "ts": ts}, ensure_ascii=False) + "\n")
            _chmod_private(tdir / "events.jsonl", 0o600)
            self._project_event(tdir, ev)
            return ev

    def _project_event(self, tdir: Path, ev: Event) -> None:
        """更新 task.json 投影。"""
        tj = self._read_task_json(tdir)
        if tj is None:
            return
        if ev.type == EventType.STATUS_CHANGED:
            tj["status"] = ev.payload["to"]
        elif ev.type == EventType.PRIORITY_CHANGED:
            tj["priority"] = ev.payload["priority"]
        tj["updated_at"] = ev.ts
        self._write_task_json(tdir, tj)

    @staticmethod
    def _read_task_json(tdir: Path, retries: int = 3) -> Optional[dict]:
        """读 task.json；写入竞态导致空文件/半截 JSON 时短暂重试（SSE 轮询与 append_event 并发）。"""
        path = tdir / "task.json"
        if not path.exists():
            return None
        last_err = None
        for attempt in range(retries):
            try:
                raw = path.read_text(encoding="utf-8")
                if not raw.strip():
                    raise json.JSONDecodeError("empty task.json", raw, 0)
                return json.loads(raw)
            except json.JSONDecodeError as e:
                last_err = e
                if attempt + 1 < retries:
                    time.sleep(0.01)
        log.warning("task.json unreadable after retries: %s (%s)", tdir, last_err)
        return None

    @staticmethod
    def _write_task_json(tdir: Path, tj: dict) -> None:
        """原子落盘，避免读侧撞见空文件。"""
        _chmod_private(tdir, 0o700)
        path = tdir / "task.json"
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(tj, ensure_ascii=False, indent=2), encoding="utf-8")
        _chmod_private(tmp, 0o600)
        os.replace(tmp, path)
        _chmod_private(path, 0o600)

    def get_task(self, task_id: str) -> Optional[Task]:
        tdir = self._task_dir(task_id)
        if not tdir:
            return None
        tj = self._read_task_json(tdir)
        return _task_from_json(tj) if tj else None

    def mark_seen(self, task_id: str) -> bool:
        """用户查看了任务 → seen_at 追平 updated_at（清掉红点）。"""
        tdir = self._task_dir(task_id)
        if not tdir:
            return False
        with self._lock:
            tj = self._read_task_json(tdir)
            if tj is None:
                return False
            tj["seen_at"] = tj.get("updated_at", "")
            self._write_task_json(tdir, tj)
        return True

    def get_events(self, task_id: str, after_seq: int = 0) -> List[Event]:
        tdir = self._task_dir(task_id)
        if not tdir or not (tdir / "events.jsonl").exists():
            return []
        out = []
        # 按真正的 \n 分记录（勿用 splitlines()，见 append_event 注释）；单条坏行跳过、
        # 绝不让一条损坏记录 500 掉整个任务页（历史数据里可能有半截写入/异常字符）。
        for line in (tdir / "events.jsonl").read_text(encoding="utf-8", errors="replace").split("\n"):
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d["seq"] > after_seq:
                out.append(Event(task_id=task_id, type=d["type"], payload=d["payload"],
                                 seq=d["seq"], ts=d["ts"], id=d["seq"]))
        return out

    def set_run_cursor(self, task_id: str, run_id: str, event_id: str) -> None:
        """持久化云事件游标；高频增量不塞进事件日志，重启仍能精确 after_id 续流。"""
        tdir = self._task_dir(task_id)
        if not tdir or not event_id:
            return
        path = tdir / "run_cursor.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"run_id": run_id, "event_id": event_id,
                                   "updated_at": _utcnow()}, ensure_ascii=False), encoding="utf-8")
        _chmod_private(tmp, 0o600)
        os.replace(tmp, path)
        _chmod_private(path, 0o600)

    def get_run_cursor(self, task_id: str) -> dict:
        tdir = self._task_dir(task_id)
        path = tdir / "run_cursor.json" if tdir else None
        if not path or not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def tasks_of_project(self, project_id: str) -> List[Task]:
        pdir = self._project_dir(project_id)
        if not pdir:
            return []
        tasks_dir = pdir / ".operra" / "tasks"
        if not tasks_dir.exists():
            return []
        out = []
        for td in tasks_dir.iterdir():
            projection = self._read_task_json(td, retries=1)
            if projection:
                out.append(_task_from_json(projection))
        out.sort(key=lambda t: t.updated_at, reverse=True)
        return out

    def list_tasks(self, workspace_id: str = "ws", buckets: Optional[List[VisibleBucket]] = None) -> List[Task]:
        out = []
        for p in self.list_projects(workspace_id):
            out += self.tasks_of_project(p.id)
        out.sort(key=lambda t: t.updated_at, reverse=True)
        if buckets:
            allowed = set(buckets)
            out = [t for t in out if bucket_of(t.status) in allowed]
        return out

    def set_task_project(self, task_id: str, project_id: str) -> None:
        # File-System-Base 中项目就是 git 仓库。任务历史可以移动目录，但运行产物
        # 可能散落在整个仓库，无法原子识别并迁移；显式拒绝比制造“元数据已移动、
        # 成果仍留在旧仓库”的损坏状态更安全。由 Operator 转成可执行的人话建议。
        raise NotImplementedError("项目即仓库：已有任务不支持跨仓库移动")


def _initial_task_json(task_id: str, p: dict, ts: str) -> dict:
    return {"id": task_id, "workspace_id": p.get("workspace_id", "ws"),
            "goal": p["goal"], "title": p.get("title", ""), "status": TaskStatus.DRAFT.value,
            "priority": p.get("priority", "normal"), "acceptance": p.get("acceptance"),
            "context": p.get("context", []),
            "qca_model": p.get("qca_model"),
            "due_at": p.get("due_at"), "parent_task_id": p.get("parent_task_id"),
            "project_id": p.get("project_id"), "schedule_id": p.get("schedule_id"),
            "created_at": ts, "updated_at": ts, "seen_at": ts}


def _task_from_json(d: dict) -> Task:
    return Task(id=d["id"], workspace_id=d.get("workspace_id", "ws"), goal=d["goal"],
                title=d.get("title", ""), status=TaskStatus(d["status"]),
                priority=d.get("priority", "normal"), acceptance=d.get("acceptance"),
                context=d.get("context", []),
                qca_model=d.get("qca_model"),
                due_at=d.get("due_at"), parent_task_id=d.get("parent_task_id"),
                project_id=d.get("project_id"), schedule_id=d.get("schedule_id"),
                created_at=d.get("created_at", ""), updated_at=d.get("updated_at", ""),
                seen_at=d.get("seen_at", d.get("created_at", "")))


def _default_spec(project: Project) -> str:
    return (
        f"# {project.name} · 项目 SPEC\n\n"
        "> **本文件是这个项目的单一事实来源。** 入口索引见 `AGENTS.md`；文件地图见 `INDEX.md`。\n"
        "> **每轮收工必须回写**「当前状态 / 下一步」并 `git push`。\n\n"
        f"## 这是什么\n{project.goal or '（待补充）'}\n\n"
        f"## 目标 / 成功标准\n- {project.goal or '（待补充）'}\n\n"
        "## 持续迭代规范（刚性）\n"
        "1. **开工前**：读 `AGENTS.md` → 本文件 → `INDEX.md` → 按需读 `MEMORY.md` / `JOURNAL.md` 末尾\n"
        "2. **收工前**：更新本文件「当前状态」「下一步」；结构有变则更新 `INDEX.md`\n"
        "3. **提交**：`git add -A` → `commit`（说明本轮做了什么）→ `push origin`\n"
        "4. **定时任务**：只维护 `schedules/schedules.json`\n"
        "5. **禁止**：密钥入仓、大文件直接 commit（走 Releases + manifest）\n\n"
        "## 命名规范\n"
        "- 报告：`reports/<主题>.md`；素材：`inputs/<主题>.md`\n"
        "- 任务摘要：`tasks/<task_id>/brief.md`\n"
        "- 技能：`skills/<名>.md`\n\n"
        "## 当前状态\n（刚创建，尚未开始。）\n\n"
        "## 结构 / 约定\n（技术栈、风格、目录约定、不要做的事——随项目推进补充。）\n\n"
        "## 下一步\n（待规划：接手 agent 必须先补齐本节再动手。）\n\n"
        "## 关键资料\n（链接、参考、凭据**引用名**——真实值由 Operra 注入，不入仓。）\n\n"
        f"---\n创建于 {_utcnow()}。历史见 `JOURNAL.md`。\n")


def _default_journal(project: Project) -> str:
    return (
        f"# {project.name} · 项目日志 JOURNAL\n\n"
        "> 每完成一个任务自动追加一条（时间 / 做了什么 / 产物 / 状态）。\n"
        "> 新会话的 agent 靠它快速了解项目历史。最新在文件末尾。\n")


def _default_memory(project: Project) -> str:
    return (
        f"# {project.name} · 长期记忆 MEMORY\n\n"
        "> agent 的跨任务长期记忆：用户偏好 / 项目约定 / 踩过的坑 / 重要事实。\n"
        "> **只记会影响后续工作的东西**，一条一行；过时的删掉；太长就压缩成摘要（保养自己的大脑）。\n\n"
        "（暂无记忆。）\n")


def _parse_frontmatter(text: str):
    """极简 frontmatter：文件头 `---` 包起来的 `key: value` 行。返回 (meta, body)。
    没有 frontmatter → ({}, 全文)。不引 YAML 依赖（够用且可预期）。"""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 4)
    if end < 0:
        return {}, text
    meta = {}
    for line in text[4:end].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, text[end + 4:].lstrip("\n")


# —— AGENTS.md 入口索引（file-system-base，ADR-108）——
# 「干到哪」段夹在标记对之间，任务完成时由 update_agents_status 幂等替换。
AGENTS_STATUS_BEGIN = "<!-- operra:status:begin -->"
AGENTS_STATUS_END = "<!-- operra:status:end -->"


def _default_agents(project: Project) -> str:
    return (
        f"# AGENTS.md · {project.name}\n\n"
        "> **任何接手本仓库的 agent 先读这份索引**：项目是什么 → 干到哪 → 下一步 → 各配置文件在哪。\n"
        "> 读完索引按需打开对应文件，不必全仓扫描。\n\n"
        f"## 这个项目是什么\n{project.goal or '（待补充，见 SPEC.md）'}\n\n"
        "## 文件地图\n"
        "| 文件 | 内容 |\n|---|---|\n"
        "| `SPEC.md` | 规格：目标 / 迭代规范 / 命名 / 下一步（单一事实来源，干完活必须回写） |\n"
        "| `INDEX.md` | 文件地图：重要路径索引（复杂项目必备，结构变必须更新） |\n"
        "| `JOURNAL.md` | 历史：每任务完成自动追加一条 |\n"
        "| `MEMORY.md` | 长期记忆（存在才读） |\n"
        "| `schedules/schedules.json` | 定时任务描述 |\n"
        "| `skills/` | 技能 / 工作流（存在才读） |\n"
        "| `tasks/<task_id>/brief.md` | 各任务的人话摘要（目标 / 结果 / 产物） |\n"
        "| `artifacts/manifest.json` | 大文件产物指针（实体在 GitHub Releases，不在 git 里） |\n\n"
        "## 干到哪（任务完成时自动更新）\n"
        f"{AGENTS_STATUS_BEGIN}\n（刚创建，尚未开始。）\n{AGENTS_STATUS_END}\n\n"
        "## 下一步\n先读 `SPEC.md` 的「下一步」一节；为空就先补齐规划再动手。\n\n"
        "## 规矩\n"
        "- **每轮先读** `AGENTS.md` → `SPEC.md` → `INDEX.md`，再动手\n"
        "- **每轮收工**回写 `SPEC.md` + 必要时 `INDEX.md`，然后 `git push`\n"
        "- 大文件产物上传 GitHub Releases 并登记 `artifacts/manifest.json`，**不要 commit 大文件进 git**\n"
        "- 任何密钥 / token 不写进仓库\n")


def _default_index(project: Project) -> str:
    return (
        f"# {project.name} · 文件索引 INDEX\n\n"
        "> **复杂项目的导航地图。** agent 维护：新增/重命名重要文件后更新本表；"
        "接手时先读此表再 `Read` 目标文件，禁止全仓盲扫。\n\n"
        "## 根目录\n"
        "| 路径 | 说明 |\n|---|---|\n"
        "| `AGENTS.md` | 入口索引：项目是什么 / 干到哪 / 配置文件在哪 |\n"
        "| `SPEC.md` | 刚性规格：目标、迭代规范、命名、当前状态、下一步 |\n"
        "| `INDEX.md` | 本文件：仓库文件地图 |\n"
        "| `JOURNAL.md` | 任务历史日志（系统每任务自动追加） |\n"
        "| `MEMORY.md` | 长期记忆（跨任务持久事实） |\n"
        "| `schedules/` | 定时任务（`schedules.json`） |\n"
        "| `skills/` | 技能与工作流 |\n"
        "| `tasks/` | 各任务 `brief.md` 摘要 |\n"
        "| `reports/` | 交付报告（待创建） |\n"
        "| `inputs/` | 原始素材（待创建） |\n"
        "| `artifacts/` | 大文件 manifest 指针 |\n\n"
        "## 项目文件\n"
        "（待 agent 初始化项目时按实际结构填写；每增删重要路径即更新。）\n")
