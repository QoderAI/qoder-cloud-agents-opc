"""Oopz multi-thread lifecycle with visible extractive memory."""
from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.RLock] = {}


def _path_lock(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _LOCKS_GUARD:
        return _PATH_LOCKS.setdefault(key, threading.RLock())


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _title(messages: list[dict[str, Any]]) -> str:
    text = next((str(m.get("text") or "").strip() for m in messages if m.get("role") == "user"), "")
    text = " ".join(text.split())
    return (text[:24] + ("…" if len(text) > 24 else "")) or "新会话"


def _extractive_memory(messages: list[dict[str, Any]]) -> str:
    lines = []
    for msg in messages:
        role = "你" if msg.get("role") == "user" else "Oopz" if msg.get("role") == "bot" else "系统"
        text = " ".join(str(msg.get("text") or "").split())
        if text:
            lines.append(f"- {role}：{text[:240]}" + ("…" if len(text) > 240 else ""))
    return "\n".join(lines)[-6000:]


class ChatThreadService:
    MAX_MESSAGES = 120
    KEEP_MESSAGES = 60

    def __init__(self, project_dir: str | Path):
        self.root = Path(project_dir)
        self.path = self.root / ".operra" / "chat-threads.json"
        self.legacy_path = self.root / ".operra" / "chat.json"
        self._lock = _path_lock(self.path)

    def _load(self) -> list[dict[str, Any]]:
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8"))
            return rows if isinstance(rows, list) else []
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        try:
            legacy = json.loads(self.legacy_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            legacy = []
        if isinstance(legacy, list) and legacy:
            now = _now()
            rows = [{"id": "chat_legacy", "title": _title(legacy), "messages": legacy[-200:],
                     "memory": "", "archived": False, "created_at": now, "updated_at": now}]
            self._save(rows)
            return rows
        return []

    def _save(self, rows: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    @staticmethod
    def summary(row: dict[str, Any]) -> dict[str, Any]:
        msgs = row.get("messages") or []
        return {k: row.get(k) for k in ("id", "title", "memory", "archived", "created_at", "updated_at")} | {
            "message_count": len(msgs),
            "snippet": next((str(m.get("text") or "")[:100] for m in reversed(msgs) if m.get("text")), ""),
        }

    def list(self, *, query: str = "", archived: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            q = query.strip().lower()
            rows = [r for r in self._load() if bool(r.get("archived")) == archived]
            if q:
                rows = [r for r in rows if q in (str(r.get("title") or "") + "\n" + str(r.get("memory") or "")
                        + "\n" + "\n".join(str(m.get("text") or "") for m in r.get("messages") or [])).lower()]
            rows.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
            return [self.summary(r) for r in rows]

    def create(self, title: str = "") -> dict[str, Any]:
        with self._lock:
            now = _now()
            row = {"id": "chat_" + uuid.uuid4().hex[:12], "title": title.strip() or "新会话",
                   "messages": [], "memory": "", "archived": False, "created_at": now, "updated_at": now}
            rows = self._load(); rows.append(row); self._save(rows)
            return self.summary(row)

    def get(self, thread_id: str) -> dict[str, Any]:
        with self._lock:
            row = next((r for r in self._load() if r.get("id") == thread_id), None)
            if not row:
                raise KeyError(thread_id)
            return dict(row)

    def write_messages(self, thread_id: str, messages: list[dict[str, Any]]) -> dict[str, Any]:
        with self._lock:
            rows = self._load(); row = next((r for r in rows if r.get("id") == thread_id), None)
            if not row:
                raise KeyError(thread_id)
            clean = [m for m in messages if isinstance(m, dict) and m.get("role") and m.get("text")]
            if len(clean) > self.MAX_MESSAGES:
                compacted, clean = clean[:-self.KEEP_MESSAGES], clean[-self.KEEP_MESSAGES:]
                block = _extractive_memory(compacted)
                if block:
                    stamp = datetime.now().date().isoformat()
                    row["memory"] = (str(row.get("memory") or "").rstrip()
                                     + f"\n\n## 自动压缩 · {stamp}\n" + block).strip()[-12000:]
            row["messages"] = clean
            if row.get("title") in ("", "新会话") and clean:
                row["title"] = _title(clean)
            row["updated_at"] = _now(); self._save(rows)
            return self.summary(row)

    def update(self, thread_id: str, *, title: Any = None, memory: Any = None,
               archived: Any = None) -> dict[str, Any]:
        with self._lock:
            rows = self._load(); row = next((r for r in rows if r.get("id") == thread_id), None)
            if not row:
                raise KeyError(thread_id)
            if title is not None:
                row["title"] = str(title).strip()[:60] or row.get("title") or "新会话"
            if memory is not None:
                row["memory"] = str(memory).strip()[:12000]
            if archived is not None:
                row["archived"] = bool(archived)
            row["updated_at"] = _now(); self._save(rows)
            return self.summary(row)
