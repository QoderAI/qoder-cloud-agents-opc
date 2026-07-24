"""用户资源存储（SQLite）。与 EventStore 同库不同表；单用户，写读均加锁。"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from app.domain.resource import Resource, ResourceType, SECRET_BY_DEFAULT


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS resources (
    id           TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    project_id   TEXT,
    type         TEXT NOT NULL,
    name         TEXT NOT NULL,
    payload      TEXT NOT NULL DEFAULT '{}',
    secret       INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_res_ws ON resources(workspace_id, type);
"""


class ResourceStore:
    def __init__(self, db_path: str = ":memory:", credential_vault=None):
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self.vault = credential_vault
        self._db.executescript(_SCHEMA)
        # 旧库迁移：补 project_id 列（NULL = 工作区级；非空 = 该项目专属）。
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(resources)").fetchall()}
        if "project_id" not in cols:
            self._db.execute("ALTER TABLE resources ADD COLUMN project_id TEXT")
        self._db.commit()

    def add(self, workspace_id: str, type: ResourceType, name: str,
            payload: Optional[dict] = None, secret: Optional[bool] = None,
            project_id: Optional[str] = None) -> Resource:
        rtype = ResourceType(type)
        if secret is None:
            headers = (payload or {}).get("headers") or {}
            secret = rtype in SECRET_BY_DEFAULT or bool(headers.get("Authorization"))
        rid = "res_" + uuid.uuid4().hex[:12]
        now = _utcnow()
        original_payload = payload or {}
        stored_payload = original_payload
        if secret and self._vault_enabled():
            self.vault.set(self.vault.resource_account(rid),
                           json.dumps(original_payload, ensure_ascii=False))
            stored_payload = {"_credential_vault": True}
        with self._lock:
            self._db.execute(
                "INSERT INTO resources(id, workspace_id, project_id, type, name, payload, secret, created_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (rid, workspace_id, project_id, rtype.value, name,
                 json.dumps(stored_payload, ensure_ascii=False), 1 if secret else 0, now, now),
            )
            self._db.commit()
        return Resource(rid, workspace_id, rtype, name, original_payload, secret, now, now, project_id)

    def _vault_enabled(self) -> bool:
        return bool(self.vault and getattr(self.vault, "enabled", False))

    def list(self, workspace_id: str, type: Optional[ResourceType] = None,
             project_id: Optional[str] = None) -> List[Resource]:
        """列资源。`project_id=None` → 工作区级（project_id IS NULL）；给定 → 该项目专属。"""
        q = "SELECT * FROM resources WHERE workspace_id = ?"
        args = [workspace_id]
        if type is not None:
            q += " AND type = ?"
            args.append(ResourceType(type).value)
        q += " AND project_id IS NULL" if project_id is None else " AND project_id = ?"
        if project_id is not None:
            args.append(project_id)
        q += " ORDER BY type, name"
        with self._lock:
            rows = self._db.execute(q, args).fetchall()
        return [self._row(r) for r in rows]

    def _merged(self, workspace_id: str, rtype: ResourceType,
                project_id: Optional[str]) -> List[Resource]:
        """工作区级 + 项目级合并（同名时项目级覆盖工作区级），供注入收集器用。"""
        by_name = {r.name: r for r in self.list(workspace_id, rtype, project_id=None)}
        if project_id:
            for r in self.list(workspace_id, rtype, project_id=project_id):
                by_name[r.name] = r
        return list(by_name.values())

    def get(self, resource_id: str) -> Optional[Resource]:
        with self._lock:
            r = self._db.execute("SELECT * FROM resources WHERE id = ?", (resource_id,)).fetchone()
        return self._row(r) if r else None

    def find(self, workspace_id: str, type: ResourceType, name: str,
             project_id: Optional[str] = None) -> Optional[Resource]:
        """按 (scope, type, name) 找单个资源（用于 upsert：同名即更新）。"""
        for r in self.list(workspace_id, type, project_id):
            if r.name == name:
                return r
        return None

    def update(self, resource_id: str, payload: dict) -> bool:
        """整体替换 payload（+ 刷新 updated_at）。"""
        now = _utcnow()
        with self._lock:
            row = self._db.execute("SELECT secret FROM resources WHERE id = ?", (resource_id,)).fetchone()
            stored_payload = payload or {}
            if row and bool(row["secret"]) and self._vault_enabled():
                self.vault.set(self.vault.resource_account(resource_id),
                               json.dumps(stored_payload, ensure_ascii=False))
                stored_payload = {"_credential_vault": True}
            cur = self._db.execute(
                "UPDATE resources SET payload = ?, updated_at = ? WHERE id = ?",
                (json.dumps(stored_payload, ensure_ascii=False), now, resource_id))
            self._db.commit()
            return cur.rowcount > 0

    def delete(self, resource_id: str) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM resources WHERE id = ?", (resource_id,))
            self._db.commit()
            if cur.rowcount > 0 and self._vault_enabled():
                self.vault.delete(self.vault.resource_account(resource_id))
            return cur.rowcount > 0

    def all_of_type(self, type: ResourceType) -> List[Resource]:
        """全库某类型资源（跨工作区/项目；启动迁移用，ADR-110）。"""
        with self._lock:
            rows = self._db.execute("SELECT * FROM resources WHERE type = ?",
                                    (ResourceType(type).value,)).fetchall()
        return [self._row(r) for r in rows]

    def delete_for_project(self, project_id: str) -> int:
        """删项目时连带清掉它的项目级资源（凭证/MCP/技能）。返回删除条数。"""
        with self._lock:
            rows = self._db.execute("SELECT id FROM resources WHERE project_id = ?", (project_id,)).fetchall()
            cur = self._db.execute("DELETE FROM resources WHERE project_id = ?", (project_id,))
            self._db.commit()
            if self._vault_enabled():
                for row in rows:
                    self.vault.delete(self.vault.resource_account(row["id"]))
            return cur.rowcount

    def env_for(self, workspace_id: str, project_id: Optional[str] = None) -> dict:
        """收集 env_var 资源 → {KEY: VALUE}（工作区级 + 项目级合并，项目级覆盖）。"""
        out = {}
        for r in self._merged(workspace_id, ResourceType.ENV_VAR, project_id):
            val = r.payload.get("value")
            if val is not None:
                out[r.name] = str(val)
        return out

    def mcp_for(self, workspace_id: str, project_id: Optional[str] = None) -> list:
        """收集 mcp 资源 → [{name, ...config}]，供注入引擎（CC `--mcp-config` / QCA mcp_servers）。"""
        return [{"name": r.name, **(r.payload or {})}
                for r in self._merged(workspace_id, ResourceType.MCP, project_id)]

    def files_for(self, workspace_id: str, project_id: Optional[str] = None) -> list:
        """收集 file 资源 → [{name, content}]，供物化到工作目录/上传。"""
        return [{"name": r.name, "content": r.payload.get("content", "")}
                for r in self._merged(workspace_id, ResourceType.FILE, project_id)]

    def skill_for(self, workspace_id: str, project_id: Optional[str] = None) -> list:
        """收集 skill 资源 → [{name, ...payload}]，供注入引擎。

        两类 skill（payload 约定）：
        - **内联技能**（playbook/提示词）：payload 含 `instructions`（或 `prompt`/`content`）
          → 由 Dispatcher 渲染进人格文本，**两引擎通用**。
        - **QCA 注册技能引用**：payload 含 `skill_id` + `qca_type`（`qoder`/`custom`，默认 `custom`）
          → 注入 QCA `agent.skills`（实测形状 `{type, skill_id}`）。
        """
        return [{"name": r.name, **(r.payload or {})}
                for r in self._merged(workspace_id, ResourceType.SKILL, project_id)]

    def _row(self, r: sqlite3.Row) -> Resource:
        payload = json.loads(r["payload"])
        if bool(r["secret"]) and self._vault_enabled():
            account = self.vault.resource_account(r["id"])
            if payload.get("_credential_vault"):
                raw = self.vault.get(account)
                try:
                    payload = json.loads(raw) if raw else {}
                except json.JSONDecodeError:
                    payload = {}
            else:
                # 一次性迁移旧明文；Keychain 写成功后再擦除数据库字段。
                self.vault.set(account, json.dumps(payload, ensure_ascii=False))
                with self._lock:
                    self._db.execute("UPDATE resources SET payload=? WHERE id=?",
                                     ('{"_credential_vault": true}', r["id"]))
                    self._db.commit()
        return Resource(
            id=r["id"], workspace_id=r["workspace_id"], type=ResourceType(r["type"]),
            name=r["name"], payload=payload, secret=bool(r["secret"]),
            created_at=r["created_at"], updated_at=r["updated_at"], project_id=r["project_id"],
        )

    def close(self) -> None:
        self._db.close()
