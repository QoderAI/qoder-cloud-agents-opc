"""集中日志：控制台 + 滚动文件，出故障后可用全量 log 排查。

- 文件默认 `<OPERRA_HOME>/.operra/logs/operra.log`（5MB×5 滚动；未配置
  OPERRA_HOME 时兼容 `data/logs`），目录可用 `OPERRA_LOG_DIR` 改。
- 级别 `OPERRA_LOG_LEVEL`（默认 INFO）；`OPERRA_LOG_FILE=0` 可只留控制台。
- 用法：`from app.log import get_logger; log = get_logger("dispatch"); log.info(...) / log.exception(...)`。
  关键原则：原来 `except Exception: pass` 的地方，至少 `log.exception("...")` 留痕，别再静默吞错。
"""
from __future__ import annotations

import logging
import logging.handlers
import os
from pathlib import Path

_configured = False


def log_directory() -> Path:
    """日志目录的单一来源；避免 API 读尾日志和 logger 写入两个位置。"""
    configured = os.environ.get("OPERRA_LOG_DIR")
    if configured:
        return Path(configured).expanduser()
    home = os.environ.get("OPERRA_HOME")
    return (Path(home).expanduser() / ".operra" / "logs") if home else Path("data/logs")


def setup_logging() -> logging.Logger:
    global _configured
    root = logging.getLogger("operra")
    if _configured:
        return root
    _configured = True
    level = getattr(logging, os.environ.get("OPERRA_LOG_LEVEL", "INFO").upper(), logging.INFO)
    root.setLevel(level)
    root.propagate = False
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s | %(message)s", "%Y-%m-%d %H:%M:%S")

    ch = logging.StreamHandler()
    ch.setFormatter(fmt)
    root.addHandler(ch)

    if os.environ.get("OPERRA_LOG_FILE", "1") != "0":
        try:
            d = log_directory()
            d.mkdir(parents=True, exist_ok=True)
            try:
                d.chmod(0o700)
            except OSError:
                pass
            logfile = d / "operra.log"
            fh = logging.handlers.RotatingFileHandler(
                logfile, maxBytes=5_000_000, backupCount=5, encoding="utf-8")
            try:
                logfile.chmod(0o600)
            except OSError:
                pass
            fh.setFormatter(fmt)
            root.addHandler(fh)
            root.info("logging ready → %s (level=%s)", logfile.resolve(), logging.getLevelName(level))
        except Exception as e:  # noqa: BLE001  日志文件起不来不能让程序崩
            root.warning("file logging disabled: %s", e)
    return root


def get_logger(name: str = "") -> logging.Logger:
    """模块级 logger：get_logger('dispatch') → operra.dispatch。"""
    setup_logging()
    return logging.getLogger("operra" + (("." + name) if name else ""))
