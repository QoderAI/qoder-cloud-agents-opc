"""Official open-source repository update information."""
from __future__ import annotations

from app.version import version as current_version


SOURCE_URL = "https://github.com/QoderAI/oder-cloud-agents-opc"


class UpdateError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def source_update_info() -> dict:
    return {
        "update_available": False,
        "current": current_version(),
        "installable": False,
        "distribution": "source",
        "source_url": SOURCE_URL,
        "message": "当前为开源源码版；请在仓库中使用 git pull --ff-only 获取更新",
    }


class AppUpdateService:
    def __init__(self, _home: str):
        pass

    def check(self) -> dict:
        return source_update_info()

    def download(self) -> dict:
        raise UpdateError("not_installable", "源码版不在应用内下载安装包，请从官方仓库获取更新")

    def install(self) -> dict:
        raise UpdateError("not_installable", "源码版不支持应用内自动替换，请从官方仓库获取更新")
