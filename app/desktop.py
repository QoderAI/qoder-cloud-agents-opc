#!/usr/bin/env python3
"""Operra 桌面启动器（PyInstaller 打包入口，自进化 Phase 2）。

双击 .app 后：设置 OPERRA_HOME（默认 ~/Operra）→ 起 uvicorn → 打开浏览器。
"""
from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

from app.config.public import GITHUB_OAUTH_CLIENT_ID
from app.security.ca_bundle import configure_ca_bundle


def _repo_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[1]


def configure_runtime_environment() -> str:
    """为 Finder 启动的打包应用补齐不会从 shell 继承的公开配置。"""
    home = os.environ.get("OPERRA_HOME") or str(Path.home() / "Operra")
    os.environ.setdefault("OPERRA_HOME", home)
    if GITHUB_OAUTH_CLIENT_ID:
        os.environ.setdefault("OPERRA_GITHUB_CLIENT_ID", GITHUB_OAUTH_CLIENT_ID)
    configure_ca_bundle()
    return home


def main() -> None:
    root = _repo_root()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    home = configure_runtime_environment()
    Path(home).mkdir(parents=True, exist_ok=True)

    port = int(os.environ.get("OPERRA_PORT", "8848"))
    host = os.environ.get("OPERRA_HOST", "127.0.0.1")
    url = f"http://{host}:{port}/"

    def _serve():
        import uvicorn
        from app.api.server import app
        uvicorn.run(app, host=host, port=port, log_level="info")

    t = threading.Thread(target=_serve, name="operra-server", daemon=True)
    t.start()
    for _ in range(80):
        time.sleep(0.25)
        try:
            import urllib.request
            with urllib.request.urlopen(url, timeout=1):
                break
        except Exception:  # noqa: BLE001
            continue
    if os.environ.get("OPERRA_NO_BROWSER") != "1":
        webbrowser.open(url)
    try:
        while t.is_alive():
            time.sleep(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
