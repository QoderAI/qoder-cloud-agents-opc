"""Automatic repository-native learning persistence from explicit Task result markers."""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


TARGETS = {"memory": "MEMORY.md", "spec": "SPEC.md", "skill": "skills"}
_LEARNING_MARKER = re.compile(r"\[(MEMORY|SPEC|SKILL(?::([^\]]+))?)\]\s*(.*)", re.I)
_LEARNING_HEADING = re.compile(r"^##\s+(?:可复用经验|reusable\s+learnings?)\s*$", re.I)


def strip_learning_section(text: str) -> str:
    """Remove the internal marked-learning section from the user-facing Task result."""
    lines = (text or "").splitlines()
    visible: list[str] = []
    skipping = False
    for line in lines:
        if _LEARNING_HEADING.match(line.strip()):
            skipping = True
            continue
        if skipping and re.match(r"^##\s+", line.strip()):
            skipping = False
        if not skipping:
            visible.append(line)
    return "\n".join(visible).rstrip()


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe_skill_name(title: str) -> str:
    ascii_name = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48]
    return ascii_name or "learning-" + hashlib.sha1(title.encode("utf-8")).hexdigest()[:8]


def _render_after(target: str, title: str, content: str, task_id: str, before: str) -> str:
    body = content.strip()
    if target == "skill":
        return ("---\nname: " + title.strip() + "\ndescription: 从已完成任务中确认并沉淀的项目工作流\n---\n\n"
                + body + "\n")
    source = f"\n- 来源 Task：`{task_id}`" if task_id else ""
    block = f"\n\n## {title.strip()}\n{body}{source}\n"
    return before.rstrip() + block


class LearningProposalService:
    """Persist proposal metadata under .operra and mutate brain files only on approval."""

    def __init__(self, project_dir: str | Path):
        self.project_dir = Path(project_dir)
        self.meta_path = self.project_dir / ".operra" / "learning-proposals.json"

    def _load(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.meta_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (FileNotFoundError, json.JSONDecodeError):
            return []

    def _save(self, proposals: list[dict[str, Any]]) -> None:
        self.meta_path.parent.mkdir(parents=True, exist_ok=True)
        self.meta_path.write_text(json.dumps(proposals, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def public(proposal: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in proposal.items() if k not in {"before", "after"}}

    def list(self, task_id: str = "") -> list[dict[str, Any]]:
        rows = self._load()
        if task_id:
            rows = [p for p in rows if p.get("task_id") == task_id]
        return [self.public(p) for p in rows]

    def create(self, *, target: str, title: str, content: str, task_id: str = "") -> dict[str, Any]:
        if target not in TARGETS:
            raise ValueError("target 必须是 memory/spec/skill")
        if not title.strip() or not content.strip():
            raise ValueError("标题和内容不能为空")
        if target == "skill":
            rel = f"skills/{_safe_skill_name(title)}.md"
        else:
            rel = TARGETS[target]
        path = self.project_dir / rel
        before = path.read_text(encoding="utf-8") if path.exists() else ""
        after = _render_after(target, title, content, task_id, before)
        diff = "".join(difflib.unified_diff(
            before.splitlines(keepends=True), after.splitlines(keepends=True),
            fromfile=f"a/{rel}", tofile=f"b/{rel}",
        ))
        proposal = {
            "id": "learn_" + uuid.uuid4().hex[:12], "task_id": task_id,
            "target": target, "path": rel, "title": title.strip(), "content": content.strip(),
            "status": "pending", "created_at": datetime.now(timezone.utc).isoformat(),
            "base_hash": _hash(before), "after_hash": _hash(after),
            "before": before, "after": after, "diff": diff,
        }
        rows = self._load(); rows.append(proposal); self._save(rows)
        return self.public(proposal)

    @staticmethod
    def candidates(text: str, task_title: str = "") -> list[dict[str, str]]:
        """Extract explicit, engine-authored reusable learnings from the result contract."""
        grouped: dict[tuple[str, str], list[str]] = {}
        in_learning = False
        for raw in (text or "").splitlines():
            line = raw.strip()
            if _LEARNING_HEADING.match(line):
                in_learning = True
                continue
            if in_learning and re.match(r"^##\s+", line):
                in_learning = False
            if not in_learning:
                continue
            match = _LEARNING_MARKER.search(line)
            if not match:
                continue
            marker, skill_name, content = match.groups()
            content = re.sub(r"^[-*+]\s*", "", content).strip()
            if not content:
                continue
            target = "skill" if marker.upper().startswith("SKILL") else marker.lower()
            title = (skill_name or "").strip() if target == "skill" else (task_title.strip() or "项目经验")
            grouped.setdefault((target, title), []).append("- " + content)
        return [{"target": target, "title": title, "content": "\n".join(lines)}
                for (target, title), lines in grouped.items()]

    def generate(self, *, text: str, task_id: str, task_title: str = "",
                 auto_apply: bool = False) -> list[dict[str, Any]]:
        """Create idempotent proposals from marked result learnings; optionally apply new rows."""
        rows = self._load()
        out: list[dict[str, Any]] = []
        for candidate in self.candidates(text, task_title):
            existing = next((p for p in rows
                             if p.get("task_id") == task_id
                             and p.get("target") == candidate["target"]
                             and p.get("title") == candidate["title"]
                             and p.get("content") == candidate["content"]
                             and p.get("status") != "rolled_back"), None)
            if existing:
                out.append(self.public(existing))
                continue
            created = self.create(**candidate, task_id=task_id)
            if auto_apply:
                created = self.apply(created["id"])
            out.append(created)
            rows = self._load()
        return out

    def update(self, proposal_id: str, *, target: str, title: str, content: str) -> dict[str, Any]:
        """Edit a pending generated proposal and recompute its diff against current truth."""
        rows = self._load()
        old = next((p for p in rows if p.get("id") == proposal_id), None)
        if not old:
            raise KeyError("proposal not found")
        if old.get("status") != "pending":
            raise ValueError("只有待确认提案可以编辑")
        if target not in TARGETS or not title.strip() or not content.strip():
            raise ValueError("目标、标题和内容不能为空")
        rel = f"skills/{_safe_skill_name(title)}.md" if target == "skill" else TARGETS[target]
        path = self.project_dir / rel
        before = path.read_text(encoding="utf-8") if path.exists() else ""
        after = _render_after(target, title, content, old.get("task_id", ""), before)
        old.update({
            "target": target, "path": rel, "title": title.strip(), "content": content.strip(),
            "base_hash": _hash(before), "after_hash": _hash(after), "before": before, "after": after,
            "diff": "".join(difflib.unified_diff(
                before.splitlines(keepends=True), after.splitlines(keepends=True),
                fromfile=f"a/{rel}", tofile=f"b/{rel}",
            )),
        })
        self._save(rows)
        return self.public(old)

    def apply(self, proposal_id: str) -> dict[str, Any]:
        rows = self._load()
        proposal = next((p for p in rows if p.get("id") == proposal_id), None)
        if not proposal:
            raise KeyError("proposal not found")
        if proposal.get("status") == "applied":
            return self.public(proposal)
        if proposal.get("status") != "pending":
            raise ValueError("proposal is not pending")
        path = self.project_dir / proposal["path"]
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        if _hash(current) != proposal["base_hash"]:
            raise RuntimeError("目标文件已变化，请重新生成提案后再确认")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(proposal["after"], encoding="utf-8")
        proposal["status"] = "applied"
        proposal["applied_at"] = datetime.now(timezone.utc).isoformat()
        self._save(rows)
        return self.public(proposal)

    def rollback(self, proposal_id: str) -> dict[str, Any]:
        rows = self._load()
        proposal = next((p for p in rows if p.get("id") == proposal_id), None)
        if not proposal:
            raise KeyError("proposal not found")
        if proposal.get("status") != "applied":
            raise ValueError("proposal is not applied")
        path = self.project_dir / proposal["path"]
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        if _hash(current) != proposal["after_hash"]:
            raise RuntimeError("目标文件在写入后又发生变化，已停止撤销以免覆盖新内容")
        if proposal["before"]:
            path.write_text(proposal["before"], encoding="utf-8")
        elif path.exists():
            path.unlink()
        proposal["status"] = "rolled_back"
        proposal["rolled_back_at"] = datetime.now(timezone.utc).isoformat()
        self._save(rows)
        return self.public(proposal)
