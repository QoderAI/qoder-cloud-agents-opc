"""Public-source update information boundary (ADR-184)."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.services.app_update import AppUpdateService, UpdateError


def build_update_router(home: str) -> APIRouter:
    router = APIRouter(prefix="/api/update", tags=["update"])
    service = AppUpdateService(home)

    @router.get("/check")
    def check_update():
        try:
            return service.check()
        except UpdateError as exc:
            return {"update_available": False, "error": exc.code, "message": exc.message}

    @router.post("/download")
    def download_update():
        try:
            return service.download()
        except UpdateError as exc:
            status = 503 if exc.code in ("check_failed", "download_failed") else 400
            return JSONResponse({"error": exc.code, "message": exc.message}, status_code=status)

    @router.post("/install")
    def install_update():
        try:
            result = service.install()
        except UpdateError as exc:
            status = 503 if exc.code in ("check_failed", "download_failed") else 400
            return JSONResponse({"error": exc.code, "message": exc.message}, status_code=status)
        return result

    return router
