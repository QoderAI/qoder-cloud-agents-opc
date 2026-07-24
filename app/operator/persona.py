"""默认人格 —— 现由可定制的 AssistantProfile（Oopz）派生（ADR-018 升级 ADR-015）。

保留 DEFAULT_PERSONA 兼容旧引用；身份/风格的单一来源是 app/assistant.py。
"""
from __future__ import annotations

from app.assistant import AssistantProfile

DEFAULT_PERSONA = AssistantProfile().system_prompt()
