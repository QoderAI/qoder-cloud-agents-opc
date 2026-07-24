"""任务澄清器：用户讲不清楚时，先让 AI 提 1–2 个关键澄清问题，用户回答后再正式建任务。
一次性 QCA 文本对话（无工具、无仓库），跑客户的 QCA token。
"""
from __future__ import annotations

import json
import urllib.request
from typing import Callable, Optional

from app.engine.qca_endpoint import base_url

_SYS = ("用户想让你做一件事，但描述可能不够清楚。读他的描述，提出**1–2 个最关键的澄清问题**"
        "（从范围/目标/风格/约束/交付物里挑最该先问的），用一小段话、亲切简洁地问，不要罗列一长串。"
        "如果描述已经足够清楚，就只回复一句：已经清楚，可以直接开始。")

_CLARIFY_DONE = "已经清楚"


class Clarifier:
    def __init__(self, pat_provider, env_provider, timeout: float = 120.0):
        self._pat = pat_provider          # callable / str
        self._env = env_provider          # callable / str / None
        self.timeout = timeout
        self._agent: Optional[str] = None
        self._envid: Optional[str] = None

    def _pat_(self) -> str:
        return (self._pat() if callable(self._pat) else self._pat) or ""

    def _req(self, method, path, body=None, stream=False):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(base_url() + path, data=data, method=method)
        r.add_header("Authorization", "Bearer " + self._pat_())
        if data:
            r.add_header("Content-Type", "application/json")
        if stream:
            r.add_header("Accept", "text/event-stream")
        return urllib.request.urlopen(r, timeout=self.timeout)

    def _jget(self, method, path, body=None):
        with self._req(method, path, body) as r:
            return json.loads(r.read())

    def _ensure(self):
        from app.engine import qca_provision
        pat = self._pat_()
        if not self._envid:
            self._envid = (self._env() if callable(self._env) else self._env) or qca_provision.ensure_env(pat)
        if not self._agent:
            self._agent = qca_provision.ensure_agent(pat, "operra-clarifier", _SYS, [])   # 无工具=纯文本

    def clarify(self, goal: str) -> str:
        """返回澄清问题；已经清楚 / 无 PAT / 出错 → 返回空串（上层据此跳过澄清直接建）。"""
        if not self._pat_() or not (goal or "").strip():
            return ""
        try:
            self._ensure()
            sid = self._jget("POST", "/sessions",
                             {"agent": self._agent, "environment_id": self._envid, "title": "澄清"})["id"]
            self._jget("POST", f"/sessions/{sid}/events",
                       {"events": [{"type": "user.message", "content": [{"type": "text", "text": goal}]}]})
            final = ""
            with self._req("GET", f"/sessions/{sid}/events/stream", stream=True) as resp:
                for raw in resp:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        d = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    t = d.get("type", "")
                    if t == "agent.message":
                        txt = "".join(c.get("text", "") for c in (d.get("content") or []) if isinstance(c, dict))
                        if txt.strip():
                            final = txt
                    elif t == "session.status_idle":
                        if (d.get("stop_reason") or {}).get("type") in ("end_turn", "max_turns", None):
                            break
                    elif t == "session.error":
                        break
            try:
                self._req("POST", f"/sessions/{sid}/cancel", {}).read()
            except Exception:  # noqa: BLE001
                pass
            return "" if _CLARIFY_DONE in final else final
        except Exception:  # noqa: BLE001
            return ""
