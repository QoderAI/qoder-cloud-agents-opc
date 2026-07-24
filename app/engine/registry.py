"""QCA runtime adapter factory.

Operra has one production execution runtime: Qoder Cloud Agents.  The factory
keeps adapter construction and per-model caching out of the Dispatcher without
exposing an engine selector that cannot make a meaningful choice.
"""
from __future__ import annotations

import os
from typing import Optional

from app.engine.adapter import RunSpec
from app.engine.qca import QcaAdapter

CLOUD_QCA = "cloud_qca"


class EngineRegistry:
    """Construct and cache QCA adapters by HITL/model configuration."""

    def __init__(self):
        self._cache: dict[tuple[bool, str], QcaAdapter] = {}

    def get(self, hitl: bool = False, qca_model: Optional[str] = None) -> QcaAdapter:
        key = (hitl, qca_model or "")
        if key not in self._cache:
            self._cache[key] = self._build(hitl, qca_model=qca_model)
        return self._cache[key]

    @staticmethod
    def _build(hitl: bool, qca_model: Optional[str] = None) -> QcaAdapter:
        pat = os.environ.get("QODER_PAT")
        if not pat:
            raise RuntimeError("未配置 QCA PAT（在设置里填）")
        env = os.environ.get("QCA_ENV_ID")
        agent = os.environ.get("QCA_HITL_AGENT_ID" if hitl else "QCA_AGENT_ID")
        if not (agent and env) or qca_model:
            from app.engine.qca_provision import ensure_task_runtime

            agent, env = ensure_task_runtime(pat, model=qca_model)
            if not qca_model:
                os.environ["QCA_AGENT_ID"] = agent
                os.environ["QCA_ENV_ID"] = env
        return QcaAdapter(pat, agent, env)


__all__ = ["EngineRegistry", "RunSpec", "CLOUD_QCA"]
