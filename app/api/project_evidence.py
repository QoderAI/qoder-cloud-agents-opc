"""Project evidence HTTP surface: artifact versions and brain-change audit.

This router is deliberately read-mostly. Artifact history never mutates files;
learning audit exposes only the one safe inverse operation already protected by
content hashes.
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.services.artifact_history import ArtifactHistoryError, ArtifactHistoryService
from app.services.learning_proposals import LearningProposalService


def build_project_evidence_router(store) -> APIRouter:
    router = APIRouter(prefix="/api/projects/{project_id}", tags=["project-evidence"])

    def project_dir(project_id: str):
        try:
            return store.project_dir(project_id)
        except Exception:  # noqa: BLE001 - storage adapters may signal unknown ids differently
            return None

    @router.get("/files/history")
    def file_history(project_id: str, path: str, limit: int = 20):
        """Read the working copy and immutable Git history without duplicating artifacts."""
        directory = project_dir(project_id)
        if not directory:
            return JSONResponse({"error": "not_found", "message": "项目不存在"}, status_code=404)
        try:
            return ArtifactHistoryService(directory).list(path, limit=limit)
        except FileNotFoundError:
            return JSONResponse({"error": "not_found", "message": "文件不存在"}, status_code=404)
        except ArtifactHistoryError as exc:
            return JSONResponse({"error": "bad_path", "message": str(exc)}, status_code=400)

    @router.get("/file/version")
    def file_version(project_id: str, path: str, revision: str):
        directory = project_dir(project_id)
        if not directory:
            return JSONResponse({"error": "not_found", "message": "项目不存在"}, status_code=404)
        try:
            return ArtifactHistoryService(directory).read(path, revision)
        except FileNotFoundError as exc:
            return JSONResponse({"error": "not_found", "message": str(exc) or "版本不存在"},
                                status_code=404)
        except ArtifactHistoryError as exc:
            return JSONResponse({"error": "bad_revision", "message": str(exc)}, status_code=400)

    @router.get("/learning-audit")
    def learning_audit(project_id: str):
        """Show only automatic project-brain writes and their rollback state."""
        directory = project_dir(project_id)
        if not directory:
            return JSONResponse({"error": "not_found", "message": "项目不存在"}, status_code=404)
        tasks = {task.id: task.title for task in store.tasks_of_project(project_id)}
        rows = [row for row in LearningProposalService(directory).list()
                if row.get("status") in {"applied", "rolled_back"}]
        for row in rows:
            row["task_title"] = tasks.get(row.get("task_id", ""), "")
        return list(reversed(rows))

    @router.post("/learning-audit/{learning_id}/rollback")
    def rollback_learning(project_id: str, learning_id: str):
        directory = project_dir(project_id)
        if not directory:
            return JSONResponse({"error": "not_found", "message": "项目不存在"}, status_code=404)
        try:
            result = LearningProposalService(directory).rollback(learning_id)
        except KeyError:
            return JSONResponse({"error": "not_found", "message": "学习记录不存在"}, status_code=404)
        except (ValueError, RuntimeError) as exc:
            return JSONResponse({"error": "conflict", "message": str(exc)}, status_code=409)
        if hasattr(store, "bump_files_revision"):
            store.bump_files_revision(project_id, "learning_rollback")
        return result

    return router
