"""QCA 运行时接口与归一化事件模型。"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional


# —— 归一化数据结构（docs/05 §2）——

@dataclass
class RunSpec:
    goal: str                                   # 要干什么
    context: list[str] = field(default_factory=list)
    instructions: Optional[str] = None          # 注入的人格/系统提示词
    env: dict[str, str] = field(default_factory=dict)  # 注入的环境变量/凭证（用户资源）
    mcp: list = field(default_factory=list)     # 注入的 MCP 服务器配置（用户资源）
    skills: list = field(default_factory=list)  # 注入的技能引用（QCA agent.skills：{type, skill_id}）
    engine_opts: dict[str, Any] = field(default_factory=dict)


@dataclass
class EngineCapabilities:
    streaming: bool
    hitl: str                 # 'inline' | 'none'
    plan_exposed: bool
    pause_resume: bool
    artifact_kinds: list[str]
    concurrency: str          # 'elastic' | 'limited'
    local_fs_access: bool
    always_on: bool
    billing: str              # 'platform'
    resumable: bool


@dataclass
class RunEvent:
    """归一化事件。kind ∈ status|plan_proposed|step|action_required|artifact|log|error|done"""
    kind: str
    text: str = ""                              # 人话内容（step/done/error/action_required）
    data: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        icon = {
            "status": "·", "step": "→", "action_required": "✋",
            "artifact": "📦", "log": " ", "error": "✗", "done": "✓",
            "plan_proposed": "📋",
        }.get(self.kind, "?")
        extra = f"  {self.data}" if self.data and self.kind in ("status", "artifact", "error", "done") else ""
        return f"  {icon} [{self.kind}] {self.text}{extra}".rstrip()


class AgentRuntimeAdapter:
    """QCA 运行时适配器契约。"""
    id: str = "base"

    def capabilities(self) -> EngineCapabilities:
        raise NotImplementedError

    def health(self) -> bool:
        raise NotImplementedError

    def start_run(self, spec: RunSpec) -> str:
        """派发一次执行，返回 run_id。"""
        raise NotImplementedError

    def stream_events(self, run_id: str) -> Iterator[RunEvent]:
        """归一化事件流，直到 done/error/action_required。"""
        raise NotImplementedError

    def provide_input(self, run_id: str, text: str) -> None:
        raise NotImplementedError

    def cancel(self, run_id: str) -> None:
        raise NotImplementedError
