"""单一版本号来源（自更新/反馈都引用它）。

发版时由维护者只改这里。语义化版本 MAJOR.MINOR.PATCH。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

__version__ = "0.2.0"


def version() -> str:
    """开发态读源码版本，冻结 bundle 读构建时写入的不可变版本。"""
    override = (os.environ.get("OPERRA_BUILD_VERSION") or "").strip()
    if override:
        return override
    if getattr(sys, "frozen", False):
        try:
            data = json.loads((Path(sys._MEIPASS) / "operra-build.json").read_text(encoding="utf-8"))  # type: ignore[attr-defined]
            built = str(data.get("version") or "").strip()
            if built:
                return built
        except (OSError, ValueError, TypeError):
            pass
    return __version__
