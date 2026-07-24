"""配置应用器（ADR-018）—— 把声明式配置投影到 QCA。

协调层/Oopz 只面向声明式配置编程；QcaConfigApplier 负责修改远端
QCA Agent 对象（PUT+version）和 Files API。
"""
from __future__ import annotations

from abc import ABC, abstractmethod

# 工具权限策略（与 QCA permission_policy 对齐）
ASK, ALLOW, DENY = "ask", "allow", "deny"


class ConfigApplier(ABC):
    engine_id: str = "base"

    @abstractmethod
    def set_persona(self, system_prompt: str) -> None: ...
    @abstractmethod
    def set_tool_permission(self, tool: str, policy: str) -> None: ...
    @abstractmethod
    def set_mcp(self, servers: dict) -> None: ...        # {name: config}
    @abstractmethod
    def set_env(self, env: dict) -> None: ...            # {KEY: value}
    @abstractmethod
    def put_file(self, path: str, content: str) -> None: ...
    @abstractmethod
    def delete_file(self, path: str) -> None: ...
    @abstractmethod
    def snapshot(self) -> dict: ...                       # 当前已落地配置（验证/排障）


class QcaConfigApplier(ConfigApplier):
    """改远端 QCA Agent：GET 取当前（含 version）→ 改字段 → PUT 回（带 version）。

    实测：PATCH 405 不支持；PUT 需 `version`（乐观并发）。
    依赖一个 `agent_api`，需暴露 get_agent()/update_agent(changes)/upload_file()/delete_file()
    （见 QcaAdapter 扩展）。
    """
    engine_id = "cloud_qca"

    def __init__(self, agent_api):
        self.api = agent_api

    def set_persona(self, system_prompt: str) -> None:
        self.api.update_agent({"system": system_prompt})

    def set_tool_permission(self, tool: str, policy: str) -> None:
        agent = self.api.get_agent()
        toolsets = agent.get("tools") or [{"type": "agent_toolset_20260401", "enabled_tools": []}]
        ts = toolsets[0]
        configs = {c.get("name"): c for c in ts.get("configs", [])}
        configs[tool] = {"name": tool, "permission_policy": {"type": policy}}
        ts["configs"] = list(configs.values())
        self.api.update_agent({"tools": toolsets})

    def set_mcp(self, servers: dict) -> None:
        mcp = [{"name": n, **(c or {})} for n, c in servers.items()]
        self.api.update_agent({"mcp_servers": mcp})

    def set_env(self, env: dict) -> None:
        # QCA 不直接在 agent 上存 env；以 per-session 注入为准（Dispatcher 经 RunSpec.env）。
        # 记录到 agent.metadata 便于追溯，不作为执行注入来源。
        self.api.update_agent({"metadata": {"operra_env_keys": list(env.keys())}})

    def put_file(self, path: str, content: str) -> None:
        self.api.upload_file(path, content)        # Files API（multipart）

    def delete_file(self, path: str) -> None:
        self.api.delete_file(path)

    def snapshot(self) -> dict:
        a = self.api.get_agent()
        return {"engine": self.engine_id, "system": a.get("system"),
                "tools": a.get("tools"), "mcp_servers": a.get("mcp_servers"),
                "version": a.get("version")}
