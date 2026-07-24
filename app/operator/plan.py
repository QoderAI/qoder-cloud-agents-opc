"""任务执行计划预览（调研 #3：计划确认 HITL，引擎无 plan 暴露时的 Operra 层补齐）。"""
from __future__ import annotations

import re
from typing import List

_RESEARCH = re.compile(r"(调研|研究|分析|对比|竞品|报告)")
_BUILD = re.compile(r"(写|做|建|开发|实现|落地|页面|网站|应用|脚本|工具)")
_DATA = re.compile(r"(数据|表格|csv|统计|汇总)")


def rule_plan(goal: str) -> List[str]:
    """规则版：2–4 步可读计划，零依赖。"""
    g = (goal or "").strip()
    steps: List[str] = [
        "先读项目仓库里的 AGENTS.md、SPEC.md 和已有产物，避免重复劳动",
    ]
    if _RESEARCH.search(g):
        steps.append("按目标调研并整理要点，写入 reports/ 或更新 MEMORY.md")
    elif _DATA.search(g):
        steps.append("整理/处理数据，把结果落到仓库可读文件（表格或说明）")
    elif _BUILD.search(g):
        steps.append("在项目仓库里实现目标内容（代码/文档/页面等）")
    else:
        steps.append("按你的目标执行，把交付物写进仓库")
    steps.append("完成后 git push，把产物同步到 GitHub remote")
    return steps[:4]


class PlanPreview:
    def steps(self, goal: str) -> List[str]:
        return rule_plan(goal)
