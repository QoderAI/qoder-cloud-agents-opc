"""用户资源模型（用户要求「在前端管理自己的资源」）。

资源 = 用户挂在 Workspace 上、供任务执行时使用的东西。首批类型：
  env_var —— 环境变量（key/value，可标记 secret）
  mcp     —— MCP 服务器配置（注入到引擎，扩展工具）
  skill   —— 可复用技能/模板（名字 + 提示词/流程）
  file    —— 用户文件（名字 + 内容或路径引用），作为任务上下文/产物素材
> 渐进可扩展：将来可加 integration（邮箱/日历授权）、secret（独立保险箱）等。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional


class ResourceType(str, Enum):
    ENV_VAR = "env_var"
    MCP = "mcp"
    SKILL = "skill"
    FILE = "file"


# 这些类型默认含敏感信息，API 返回时要脱敏
SECRET_BY_DEFAULT = {ResourceType.ENV_VAR}


@dataclass
class Resource:
    id: str
    workspace_id: str
    type: ResourceType
    name: str                                  # env 的 key / mcp 服务器名 / 技能名 / 文件名
    payload: Dict[str, Any] = field(default_factory=dict)  # 类型相关内容（见下）
    secret: bool = False                       # 是否敏感（API 脱敏）
    created_at: str = ""
    updated_at: str = ""
    project_id: Optional[str] = None           # None = 工作区级；非空 = 该项目专属

    def masked(self) -> "Resource":
        """脱敏副本（secret 资源的 payload 值不外泄）。"""
        if not self.secret:
            return self
        masked_payload = {k: ("••••••" if k in ("value", "token", "content") else v)
                          for k, v in self.payload.items()}
        return Resource(self.id, self.workspace_id, self.type, self.name,
                        masked_payload, self.secret, self.created_at, self.updated_at, self.project_id)
