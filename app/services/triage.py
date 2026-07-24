"""Triage —— 判断任务信息是否充足（docs/02 状态机 `Triage`/`Clarifying`，docs/01 J1）。

信息够 → 直接排队执行；不够 → 进 Clarifying，**一次性**问清关键问题（不挤牙膏，J1）。
使用确定性规则判断，避免把任务创建依赖于本机额外 CLI。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class TriageResult:
    sufficient: bool
    questions: List[str] = field(default_factory=list)


class Triage:
    def assess(self, goal: str, context: Optional[List[str]] = None) -> TriageResult:
        raise NotImplementedError


# 「做个X / 弄一下 / 写个东西」这类过短含糊的诉求
_VAGUE_PAT = re.compile(r"^(做|弄|搞|整|写|来|帮我做|帮我弄|帮我搞)(个|一个|一下|下|点)?.{0,3}$")

_DEFAULT_QUESTIONS = [
    "你想要的最终结果具体是什么？（形式 / 范围）",
    "给谁用、有没有参考或风格偏好？",
    "有截止时间吗？",
]


class RuleBasedTriage(Triage):
    """启发式：过短或明显含糊 → 需澄清；否则放行。"""

    def __init__(self, min_len: int = 6):
        self.min_len = min_len

    def assess(self, goal: str, context: Optional[List[str]] = None) -> TriageResult:
        g = (goal or "").strip()
        # 有上下文（附件/链接）通常意味着信息更足，放宽
        has_ctx = bool(context)
        vague = bool(_VAGUE_PAT.fullmatch(g)) or (len(g) < self.min_len and not has_ctx)
        if vague:
            return TriageResult(False, list(_DEFAULT_QUESTIONS))
        return TriageResult(True, [])
