"""pytest 钩子：IDE 沙箱常禁止 git 写 .git/hooks，依赖 git 的用例在此环境跳过。"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

# 测试日志只走控制台捕获，绝不混入用户排障用的 data/logs/operra.log。
os.environ.setdefault("OPERRA_LOG_FILE", "0")
# 绝大多数单测使用占位 Token 且不得访问真实外网；凭证真验由专门用例显式打开并 mock。
os.environ.setdefault("OPERRA_CREDENTIAL_VERIFY", "0")
os.environ.setdefault("OPERRA_DISABLE_KEYCHAIN", "1")

_GIT_MODULES = frozenset({
    "test_git_sync",
    "test_git_humanize",
    "test_project_pull",
    "test_interrupt",
    "test_qca_sync",
    "test_turn_cancelled",
    "test_fs_contract",
    "test_fs_journal",
    "test_artifact_history",
    "test_evolve",
})

_git_ok: bool | None = None


def _probe_git() -> bool:
    global _git_ok
    if _git_ok is not None:
        return _git_ok
    base = Path(__file__).resolve().parent.parent / "data" / "_pytest_git_probe"
    base.mkdir(parents=True, exist_ok=True)
    d = tempfile.mkdtemp(dir=str(base), prefix="probe-")
    try:
        r = subprocess.run(["git", "init", "-q", d], capture_output=True, timeout=15)
        _git_ok = r.returncode == 0
    except Exception:
        _git_ok = False
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return _git_ok


def pytest_collection_modifyitems(config, items):
    if _probe_git():
        return
    skip = pytest.mark.skip(
        reason="当前环境无法运行 git 子进程（常见于 IDE 沙箱）；请在本机终端执行 ./scripts/test.sh"
    )
    for item in items:
        mod = item.module.__name__.rsplit(".", 1)[-1]
        if mod in _GIT_MODULES:
            item.add_marker(skip)
