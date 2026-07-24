"""用用户的 QCA PAT 自动 provision 任务运行时所需的 agent + environment（按名复用,幂等）。

让用户"只填 QCA PAT"就能用：缺 QCA_AGENT_ID/QCA_ENV_ID 时,用 PAT 现建/复用一套。
只用标准库。
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from typing import Callable, Optional, Tuple

from app.fs.contract import qca_agent_system_prompt
from app.engine.qca_endpoint import GLOBAL_BASE, base_url

# Backward-compatible public constant for probes/tests that construct fake
# international-gateway requests. Runtime routing uses ``base_url()`` below.
BASE = GLOBAL_BASE

DEFAULT_MODEL = "ultimate"  # 文档示例；账号未启用时会由 resolve_enabled_model 自动换用可用项

# 任务运行时 vs Oopz 管理助手：独立 environment（同一 PAT，不同沙箱用途）
TASK_ENV_NAME = "operra-rt-env"
OOPZ_ENV_NAME = "operra-oopz-env"

_TASK_TOOLS = [{"type": "agent_toolset_20260401",
                "enabled_tools": ["Bash", "Read", "Write", "Edit", "Glob", "Grep"]}]
_TASK_SYS = qca_agent_system_prompt()


def _req(method: str, path: str, pat: str, body=None, opener: Optional[Callable] = None,
         base: Optional[str] = None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request((base or base_url()).rstrip("/") + path, data=data, method=method)
    r.add_header("Authorization", "Bearer " + pat)
    if data:
        r.add_header("Content-Type", "application/json")
    with (opener or (lambda req: urllib.request.urlopen(req, timeout=60)))(r) as resp:
        return json.loads(resp.read())


def _find(listing, name):
    for a in (listing.get("data") if isinstance(listing, dict) else listing) or []:
        if a.get("name") == name:
            return a["id"]
    return None


def list_enabled_models(pat: str, opener: Optional[Callable] = None) -> list[str]:
    """GET /models：返回当前 PAT 下已启用的 model id 列表。"""
    try:
        resp = _req("GET", "/models", pat, opener=opener)
        items = (resp.get("data") if isinstance(resp, dict) else resp) or []
        return [m["id"] for m in items if m.get("is_enabled") and m.get("id")]
    except Exception:  # noqa: BLE001
        return []


def resolve_enabled_model(pat: str, preferred: Optional[str] = None,
                          opener: Optional[Callable] = None) -> str:
    """选一个当前账号可用的 model。preferred 已启用则优先；否则用 DEFAULT_MODEL 或列表首项。"""
    enabled = list_enabled_models(pat, opener=opener)
    if preferred and (not enabled or preferred in enabled):
        return preferred
    if DEFAULT_MODEL in enabled:
        return DEFAULT_MODEL
    if enabled:
        return enabled[0]
    return preferred or DEFAULT_MODEL


def pick_task_model(pat: str, model: Optional[str] = None,
                    opener: Optional[Callable] = None) -> str:
    """校验并解析任务 model：须在 PAT 已启用列表内（空则用账号默认）。"""
    enabled = list_enabled_models(pat, opener=opener)
    if model:
        if enabled and model not in enabled:
            raise ValueError(f"model '{model}' 对当前 QCA 账号不可用")
        return resolve_enabled_model(pat, preferred=model, opener=opener)
    return resolve_enabled_model(pat, opener=opener)


def ensure_env(pat: str, name: str = TASK_ENV_NAME, opener: Optional[Callable] = None) -> str:
    eid = _find(_req("GET", "/environments?limit=100", pat, opener=opener), name)
    if eid:
        return eid
    return _req("POST", "/environments", pat,
                {"name": name, "config": {"type": "cloud", "networking": {"type": "unrestricted"}}},
                opener=opener)["id"]


def ensure_oopz_env(pat: str, opener: Optional[Callable] = None) -> str:
    """Oopz 管理会话专用沙箱（不挂用户仓库，只跑 custom-tool 桥）。"""
    return ensure_env(pat, name=OOPZ_ENV_NAME, opener=opener)


def ensure_task_env(pat: str, opener: Optional[Callable] = None) -> str:
    """任务运行时专用沙箱（clone 用户仓库、联网、产物 push）。"""
    return ensure_env(pat, name=TASK_ENV_NAME, opener=opener)


def ensure_agent(pat: str, name: str, system: str, tools: list,
                 model: Optional[str] = None, opener: Optional[Callable] = None) -> str:
    aid = _find(_req("GET", "/agents?limit=100", pat, opener=opener), name)
    if aid:
        return aid
    resolved = resolve_enabled_model(pat, preferred=model, opener=opener)
    prompt_field = "instructions" if ".com.cn/" in base_url() else "system"
    return _req("POST", "/agents", pat,
                {"name": name, "model": resolved, prompt_field: system, "tools": tools},
                opener=opener)["id"]


def ensure_task_runtime(pat: str, model: Optional[str] = None,
                        opener: Optional[Callable] = None) -> Tuple[str, str]:
    """返回 (task_agent_id, task_env_id)，按名复用。与 Oopz 的 agent/env 完全独立。
    model：任务创建时选定的 QCA model id；不同 model 用不同 agent 名复用。"""
    sig = hashlib.sha1((_TASK_SYS + json.dumps(_TASK_TOOLS)).encode()).hexdigest()[:8]
    resolved = resolve_enabled_model(pat, preferred=model, opener=opener)
    safe = re.sub(r"[^a-zA-Z0-9._-]", "-", resolved)[:48]
    agent = ensure_agent(pat, f"operra-task-runtime-{sig}-{safe}", _TASK_SYS, _TASK_TOOLS,
                         model=resolved, opener=opener)
    return agent, ensure_task_env(pat, opener=opener)
