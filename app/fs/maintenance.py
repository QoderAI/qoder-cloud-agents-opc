"""项目大脑保养（file-system-base §6）：JOURNAL 按月归档、MEMORY 过长压实。"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Tuple

_ENTRY_RE = re.compile(r"^## (\d{4}-\d{2}-\d{2})", re.MULTILINE)


def _utc_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _split_journal(text: str) -> Tuple[str, List[Tuple[str, str, str]]]:
    """返回 (header, [(month, date_prefix, body), ...])。"""
    if not text.strip():
        return "", []
    m = _ENTRY_RE.search(text)
    if not m:
        return text.rstrip(), []
    header = text[: m.start()].rstrip()
    entries: List[Tuple[str, str, str]] = []
    for em in _ENTRY_RE.finditer(text):
        date_prefix = em.group(1)
        start = em.start()
        nxt = _ENTRY_RE.search(text, em.end())
        end = nxt.start() if nxt else len(text)
        body = text[start:end].rstrip()
        entries.append((date_prefix[:7], date_prefix, body))
    return header, entries


def rotate_journal(journal_path: Path, archive_dir: Path, keep_month: str | None = None) -> bool:
    """把非当月条目滚进 archive/journal-YYYY-MM.md，JOURNAL 只留当月 + 归档摘要。"""
    if not journal_path.exists():
        return False
    keep_month = keep_month or _utc_month()
    text = journal_path.read_text(encoding="utf-8")
    header, entries = _split_journal(text)
    if not entries:
        return False
    to_archive: dict[str, list] = {}
    kept: list[str] = []
    for month, _, body in entries:
        if month == keep_month:
            kept.append(body)
        else:
            to_archive.setdefault(month, []).append(body)
    if not to_archive:
        return False
    archive_dir.mkdir(parents=True, exist_ok=True)
    for month, bodies in sorted(to_archive.items()):
        af = archive_dir / f"journal-{month}.md"
        block = "\n\n".join(bodies)
        if af.exists():
            old = af.read_text(encoding="utf-8").rstrip()
            af.write_text(old + "\n\n" + block + "\n", encoding="utf-8")
        else:
            af.write_text(f"# 项目日志归档 · {month}\n\n{block}\n", encoding="utf-8")
    archived_note = "、".join(f"`archive/journal-{m}.md`" for m in sorted(to_archive))
    parts = [header] if header else []
    parts.append(f"> 较早条目已归档至 {archived_note}（{datetime.now(timezone.utc).strftime('%Y-%m-%d')} 自动轮转）。")
    parts.extend(kept)
    journal_path.write_text("\n\n".join(p for p in parts if p) + "\n", encoding="utf-8")
    return True


def compact_memory(memory_path: Path, archive_dir: Path, max_chars: int = 4500) -> bool:
    """MEMORY 超限时把较早正文滚进 archive/memory-YYYY-MM.md，保留头部说明 + 近期内容。"""
    if not memory_path.exists():
        return False
    text = memory_path.read_text(encoding="utf-8")
    if len(text) <= max_chars:
        return False
    lines = text.splitlines()
    header_end = 0
    for i, line in enumerate(lines):
        if line.startswith("## ") or (line and not line.startswith(">") and not line.startswith("#") and i > 3):
            header_end = i
            break
    header = "\n".join(lines[:header_end]).rstrip()
    body = "\n".join(lines[header_end:]).strip()
    if len(body) <= max_chars // 2:
        return False
    cut = len(body) - max_chars // 2
    archived = body[:cut].strip()
    kept = body[cut:].strip()
    month = _utc_month()
    archive_dir.mkdir(parents=True, exist_ok=True)
    af = archive_dir / f"memory-{month}.md"
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    chunk = f"## 压实归档 · {stamp}\n\n{archived}\n"
    if af.exists():
        old = af.read_text(encoding="utf-8").rstrip()
        af.write_text(old + "\n\n" + chunk, encoding="utf-8")
    else:
        af.write_text(f"# 长期记忆归档 · {month}\n\n{chunk}", encoding="utf-8")
    note = f"> 较早记忆已压实至 `archive/memory-{month}.md`（{stamp} 自动保养）。"
    parts = [p for p in [header, note, kept] if p]
    memory_path.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    return True


def maintain_project_brain(project_dir: str | Path) -> dict:
    """对单个项目目录执行 JOURNAL 轮转 + MEMORY 压实。返回 {'journal': bool, 'memory': bool}。"""
    pdir = Path(project_dir)
    archive = pdir / "archive"
    return {
        "journal": rotate_journal(pdir / "JOURNAL.md", archive),
        "memory": compact_memory(pdir / "MEMORY.md", archive),
    }
