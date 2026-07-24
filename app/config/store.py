"""声明式工作区配置存储（ADR-018）：助手 profile + 工具权限（per-workspace）。

资源（mcp/env/file/skill）仍在 ResourceStore；本表只存 assistant + tool 权限。
两者合起来 = 声明式 WorkspaceConfig 的单一事实来源，由Oopz 经 LUI 编辑。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Dict

from app.assistant import AssistantProfile

_SCHEMA = """
CREATE TABLE IF NOT EXISTS workspace_config (
    workspace_id   TEXT PRIMARY KEY,
    assistant_json TEXT NOT NULL DEFAULT '{}',
    tool_perms_json TEXT NOT NULL DEFAULT '{}',
    git_json       TEXT NOT NULL DEFAULT '{}',
    updated_at     TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ConfigStore:
    def __init__(self, db_path: str = ":memory:"):
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._db.executescript(_SCHEMA)
        # 迁移：旧库可能没有 git_json / qca_json 列
        cols = [r[1] for r in self._db.execute("PRAGMA table_info(workspace_config)").fetchall()]
        if "git_json" not in cols:
            self._db.execute("ALTER TABLE workspace_config ADD COLUMN git_json TEXT NOT NULL DEFAULT '{}'")
        if "qca_json" not in cols:
            self._db.execute("ALTER TABLE workspace_config ADD COLUMN qca_json TEXT NOT NULL DEFAULT '{}'")
        self._db.commit()

    def _row(self, ws: str):
        with self._lock:
            return self._db.execute("SELECT * FROM workspace_config WHERE workspace_id=?", (ws,)).fetchone()

    def get_assistant(self, ws: str) -> AssistantProfile:
        r = self._row(ws)
        return AssistantProfile.from_dict(json.loads(r["assistant_json"])) if r else AssistantProfile()

    def set_assistant(self, ws: str, profile: AssistantProfile) -> AssistantProfile:
        with self._lock:
            self._db.execute(
                "INSERT INTO workspace_config(workspace_id, assistant_json, updated_at) VALUES(?,?,?)"
                " ON CONFLICT(workspace_id) DO UPDATE SET assistant_json=excluded.assistant_json, updated_at=excluded.updated_at",
                (ws, json.dumps(profile.to_dict(), ensure_ascii=False), _now()),
            )
            self._db.commit()
        return profile

    def tool_permissions(self, ws: str) -> Dict[str, str]:
        r = self._row(ws)
        return json.loads(r["tool_perms_json"]) if r else {}

    def set_tool_permission(self, ws: str, tool: str, policy: str) -> Dict[str, str]:
        perms = self.tool_permissions(ws)
        perms[tool] = policy
        with self._lock:
            self._db.execute(
                "INSERT INTO workspace_config(workspace_id, tool_perms_json, updated_at) VALUES(?,?,?)"
                " ON CONFLICT(workspace_id) DO UPDATE SET tool_perms_json=excluded.tool_perms_json, updated_at=excluded.updated_at",
                (ws, json.dumps(perms, ensure_ascii=False), _now()),
            )
            self._db.commit()
        return perms

    def get_git(self, ws: str) -> Dict[str, str]:
        """工作区 GitHub 配置（默认 PAT 等）。"""
        r = self._row(ws)
        return json.loads(r["git_json"]) if r and "git_json" in r.keys() else {}

    def set_git(self, ws: str, git: Dict[str, str]) -> Dict[str, str]:
        with self._lock:
            self._db.execute(
                "INSERT INTO workspace_config(workspace_id, git_json, updated_at) VALUES(?,?,?)"
                " ON CONFLICT(workspace_id) DO UPDATE SET git_json=excluded.git_json, updated_at=excluded.updated_at",
                (ws, json.dumps(git, ensure_ascii=False), _now()),
            )
            self._db.commit()
        return git

    def get_qca(self, ws: str) -> Dict[str, str]:
        """工作区 QCA 配置（QODER_PAT 等）。"""
        r = self._row(ws)
        return json.loads(r["qca_json"]) if r and "qca_json" in r.keys() else {}

    def set_qca(self, ws: str, qca: Dict[str, str]) -> Dict[str, str]:
        with self._lock:
            self._db.execute(
                "INSERT INTO workspace_config(workspace_id, qca_json, updated_at) VALUES(?,?,?)"
                " ON CONFLICT(workspace_id) DO UPDATE SET qca_json=excluded.qca_json, updated_at=excluded.updated_at",
                (ws, json.dumps(qca, ensure_ascii=False), _now()),
            )
            self._db.commit()
        return qca

    def close(self) -> None:
        self._db.close()
