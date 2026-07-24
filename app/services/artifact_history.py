"""Read-only, Git-backed version history for project artifacts.

The repository remains the source of truth.  This service never creates its own
copies of files: it projects the working tree plus immutable Git commits into a
small API that the UI can browse.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


_REVISION = re.compile(r"^[0-9a-f]{40}$")
_MAX_TEXT_BYTES = 1_048_576


class ArtifactHistoryError(ValueError):
    """A safe, user-facing artifact history error."""


def _safe_relative(path: str) -> str:
    raw = (path or "").replace("\\", "/").strip()
    rel = PurePosixPath(raw)
    if not raw or rel.is_absolute() or ".." in rel.parts:
        raise ArtifactHistoryError("路径不允许")
    if any(part in {".git", ".operra"} for part in rel.parts):
        raise ArtifactHistoryError("路径不允许")
    return rel.as_posix()


def _git(project_dir: Path, args: list[str]) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(
            ["git", *args], cwd=project_dir, capture_output=True, timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ArtifactHistoryError("暂时无法读取版本历史") from exc


def _text_payload(data: bytes) -> dict[str, Any]:
    if len(data) > _MAX_TEXT_BYTES:
        return {"content": "", "binary": True, "message": "这个版本超过 1MB，请下载后查看"}
    if b"\x00" in data:
        return {"content": "", "binary": True, "message": "这个版本不是文本文件，无法在线预览"}
    try:
        return {"content": data.decode("utf-8"), "binary": False, "message": ""}
    except UnicodeDecodeError:
        return {"content": "", "binary": True, "message": "这个版本无法以文本方式预览"}


class ArtifactHistoryService:
    def __init__(self, project_dir: str | Path):
        self.project_dir = Path(project_dir).resolve()

    def _working_file(self, path: str) -> tuple[str, Path]:
        rel = _safe_relative(path)
        file_path = (self.project_dir / rel).resolve()
        try:
            file_path.relative_to(self.project_dir)
        except ValueError as exc:
            raise ArtifactHistoryError("路径不允许") from exc
        if not file_path.exists() or not file_path.is_file():
            raise FileNotFoundError(rel)
        return rel, file_path

    def list(self, path: str, *, limit: int = 20) -> list[dict[str, Any]]:
        rel, file_path = self._working_file(path)
        data = file_path.read_bytes()
        rows: list[dict[str, Any]] = [{
            "revision": "current",
            "short_revision": "current",
            "date": datetime.fromtimestamp(file_path.stat().st_mtime, timezone.utc).isoformat(),
            "message": "当前文件",
            "current": True,
            "sha256": hashlib.sha256(data).hexdigest(),
        }]
        if not (self.project_dir / ".git").exists():
            return rows

        result = _git(self.project_dir, [
            "log", "--follow", f"--max-count={max(1, min(int(limit), 100))}",
            "--format=%H%x1f%aI%x1f%s%x1e", "--", rel,
        ])
        if result.returncode != 0:
            return rows
        for record in result.stdout.decode("utf-8", "replace").split("\x1e"):
            record = record.strip()
            if not record:
                continue
            fields = record.split("\x1f", 2)
            if len(fields) != 3 or not _REVISION.fullmatch(fields[0]):
                continue
            revision, date, message = fields
            rows.append({
                "revision": revision,
                "short_revision": revision[:8],
                "date": date,
                "message": message or "保存的版本",
                "current": False,
            })
        return rows

    def read(self, path: str, revision: str) -> dict[str, Any]:
        rel, file_path = self._working_file(path)
        if revision == "current":
            payload = _text_payload(file_path.read_bytes())
            return {"path": rel, "revision": revision, **payload}
        if not _REVISION.fullmatch(revision or ""):
            raise ArtifactHistoryError("版本标识不允许")
        result = _git(self.project_dir, ["show", f"{revision}:{rel}"])
        if result.returncode != 0:
            raise FileNotFoundError("这个历史版本中找不到该文件")
        return {"path": rel, "revision": revision, **_text_payload(result.stdout)}
