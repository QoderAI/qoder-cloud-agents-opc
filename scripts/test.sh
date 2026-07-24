#!/usr/bin/env bash
# 全量单测（需完整 git 子进程权限；IDE 沙箱内请在本机终端跑此脚本）
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python -m pytest tests/ -q "$@"
