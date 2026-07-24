"""Oopz 实时能力快照：只从当前 registry/连接状态投影，不含任何秘密值。"""
from __future__ import annotations

import hashlib
import json
from typing import Iterable


_ACTION_LABELS = {
    "list_projects": "查看项目",
    "list_tasks": "查看任务",
    "get_task": "查看任务快照",
    "create_project": "创建项目",
    "create_task": "创建任务",
    "cancel_task": "取消任务",
    "revise_task": "把修改意见转交任务",
    "list_qca_models": "查看可用执行模型",
    "get_settings": "查看工作台设置",
    "set_config": "修改非密钥设置",
    "list_project_resources": "查看项目连接器和技能",
    "add_connector": "添加或更新连接器",
    "remove_connector": "删除连接器",
    "add_skill": "添加或更新内联技能",
    "remove_skill": "删除技能",
    "get_capabilities": "查看当前能力快照",
}


def build_capability_snapshot(*, tool_names: Iterable[str], qca_connected: bool,
                              github_connected: bool, lui_engine: str) -> dict:
    """生成可给模型/API 的权威快照；输入只有布尔/枚举/工具名，天然不接触密钥。"""
    tools = sorted({str(x) for x in tool_names if x})
    available = [_ACTION_LABELS[n] for n in tools if n in _ACTION_LABELS]
    snap = {
        "authoritative": True,
        "connections": {
            "cloud_run": bool(qca_connected),
            "github": bool(github_connected),
        },
        "engines": {
            "oopz": lui_engine or "cloud",
            "task_runtime": "cloud_qca",
            "supported_task_runtimes": ["cloud_qca"],
        },
        "ready": {
            "oopz": bool(qca_connected),
            "create_project": bool(qca_connected and github_connected),
            "create_task": bool(qca_connected and github_connected),
        },
        "tools": tools,
        "available_actions": available,
        "boundaries": {
            "credentials": "只能在设置/项目凭证页配置，Oopz 不读取或回显密钥",
            "artifact_apply": "已废弃；只支持预览、复制、下载与仓库内继续迭代",
            "distribution": "官方 GitHub 仓库提供可运行、可贡献的开源源码；源码版通过 git pull 显式更新，不提供应用内自动替换",
            "proactive_coach": "已废弃；不做今日简报、需要你分组或主动参谋长",
            "cost_estimate": "暂缓；当前不承诺任务成本预估",
        },
    }
    canonical = json.dumps(snap, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    snap["capability_version"] = hashlib.sha256(canonical.encode()).hexdigest()[:12]
    return snap
