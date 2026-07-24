"""幂等资源置备（ADR-012 §8.2）：agent/environment 按名查找-复用，否则创建。

解决实测发现的「同名 agent 重复创建报 Version or state conflict」。
核心是纯函数 `ensure_by_name`（可单测）；QCA 具体的 list/create 调用在 registry 注入。
"""
from __future__ import annotations

from typing import Callable, List, Tuple


def ensure_by_name(existing: List[dict], create: Callable[[], dict], name: str) -> Tuple[str, bool]:
    """按 name 在 existing 里找；命中→复用其 id；否则调 create() 新建。

    返回 (id, created)：created=True 表示这次新建、False 表示复用已有。
    """
    for r in existing or []:
        if r.get("name") == name:
            return r["id"], False
    created = create()
    return created["id"], True


def provision_qca(adapter, agent_name: str, env_name: str,
                  system: str = "", tools=None) -> Tuple[str, str]:
    """幂等置备 QCA 的 agent + environment（按名复用，否则新建）。返回 (agent_id, env_id)。

    adapter 需暴露 list_agents/create_agent/list_environments/create_environment（见 QcaAdapter）。
    """
    agent_id, _ = ensure_by_name(
        adapter.list_agents(),
        lambda: adapter.create_agent(agent_name, system=system, tools=tools),
        agent_name,
    )
    env_id, _ = ensure_by_name(
        adapter.list_environments(),
        lambda: adapter.create_environment(env_name),
        env_name,
    )
    return agent_id, env_id
