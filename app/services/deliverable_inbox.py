"""Project file projection for the deliverable-first inbox (ADR-137).

The repository remains the source of truth.  This module only adds a read-time
classification and provenance projection; it never moves or rewrites files.
"""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import PurePosixPath
from typing import Any


_BRAIN_FILES = {"AGENTS.md", "SPEC.md", "MEMORY.md", "JOURNAL.md", "INDEX.md"}
_BRAIN_DIRS = {"skills", "schedules", "tasks"}
_DELIVERABLE_DIRS = {"reports", "deliverables", "output", "outputs"}


def normalize_artifact_ref(ref: Any) -> str:
    """Return a repository-relative artifact ref when it is safe and usable."""
    value = str(ref or "").strip().replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    if not value or value.startswith(("/", "file:", "http:", "https:")):
        return ""
    parts = PurePosixPath(value).parts
    if not parts or ".." in parts:
        return ""
    return "/".join(parts)


def file_bucket(path: str, artifact_paths: set[str]) -> str:
    """Classify a repository file as deliverable, project file, or project brain."""
    clean = normalize_artifact_ref(path)
    parts = PurePosixPath(clean).parts
    if not parts:
        return "project"
    if clean == "artifacts/manifest.json" or parts[0] in _BRAIN_DIRS or clean in _BRAIN_FILES:
        return "brain"
    if clean in artifact_paths or parts[0] in _DELIVERABLE_DIRS:
        return "deliverable"
    return "project"


def build_file_inbox(
    files: Iterable[dict[str, Any]],
    task_artifacts: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Enrich raw repository files with stable bucket, source and verification data.

    ``task_artifacts`` items may carry task_id/task_title in addition to the
    persisted artifact fields.  When more than one task registered the same
    path, the latest item supplied wins.
    """
    sources: dict[str, dict[str, Any]] = {}
    artifact_paths: set[str] = set()
    for artifact in task_artifacts:
        if artifact.get("kind") != "file":
            continue
        path = normalize_artifact_ref(artifact.get("ref") or artifact.get("name"))
        if not path:
            continue
        artifact_paths.add(path)
        sources[path] = {
            "type": "task",
            "task_id": artifact.get("task_id") or "",
            "task_title": artifact.get("task_title") or "",
            "preview": artifact.get("preview") or "",
            "provenance": artifact.get("provenance") or "registered",
        }

    out: list[dict[str, Any]] = []
    for file in files:
        path = normalize_artifact_ref(file.get("path"))
        if not path:
            continue
        source = sources.get(path)
        bucket = file_bucket(path, artifact_paths)
        if source:
            inferred = source.get("provenance") == "mentioned"
            verification = {"state": "mentioned" if inferred else "registered",
                            "label": "任务结果中提及" if inferred else "任务已登记"}
        elif bucket == "deliverable":
            source = {"type": "repository", "task_id": "", "task_title": "", "preview": ""}
            verification = {"state": "repository", "label": "已在交付目录"}
        else:
            source = {"type": "repository", "task_id": "", "task_title": "", "preview": ""}
            verification = {"state": "repository", "label": "已在项目仓库"}
        out.append({**file, "path": path, "bucket": bucket, "source": source,
                    "verification": verification})
    return out
