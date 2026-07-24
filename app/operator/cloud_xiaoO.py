"""云端 Oopz（ADR-027）：Oopz = 一段 QCA 会话（客户 QCA token 计费），
通过 custom-tool 循环调用 Operra 工具（建项目/建任务/列项目…）。

本地 app 是Oopz 的"宿主+双手"：转发用户消息 → 流式 → 遇到 custom_tool_use 就在本地
执行对应工具 → 回填 user.custom_tool_result → 直到 end_turn，返回Oopz 的最终回复。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from app.assistant import AssistantProfile
from app.engine.qca_endpoint import base_url
from app.engine.resilience import recovery_event


class CloudXiaoO:
    def __init__(self, workspace_root: str, pat, environment_id=None,
                 registry: dict = None, profile: Optional[AssistantProfile] = None,
                 runner: Optional[Callable] = None, timeout: float = 240.0,
                 env_provider: Optional[Callable[[], str]] = None,
                 capability_provider: Optional[Callable[[str], dict]] = None):
        """pat 可为字符串或返回当前 PAT 的 callable。
        environment_id / env_provider：Oopz 专用 QCA 沙箱（与任务运行时 env 分离）。
        env_provider 优先；均为空则用 PAT 自动 provision operra-oopz-env。"""
        # 兼容旧调用：CloudXiaoO(root, pat, env_id, registry_dict) 第四参是 registry
        if isinstance(environment_id, dict) and registry is None:
            registry, environment_id = environment_id, None
        self.root = Path(workspace_root)
        self._pat_arg = pat
        self._env_provider = env_provider
        self._capability_provider = capability_provider
        self.env_id = environment_id if isinstance(environment_id, str) else None
        self.registry = registry or {}
        self.profile = profile or AssistantProfile()
        self.timeout = timeout
        self._runner = runner  # 可注入（单测：跳过真网络）
        self._marker = self.root / ".operra" / "xiaoO.json"
        self._marker.parent.mkdir(parents=True, exist_ok=True)
        self._agent_id: Optional[str] = None
        self._sessions: dict = {}   # ws -> session_id
        self._seen: dict = {}       # ws -> set(已处理过的事件 id)，跨轮去重（QCA 流每轮回放全history）

    def _pat(self) -> str:
        return (self._pat_arg() if callable(self._pat_arg) else self._pat_arg) or ""

    def reset(self):
        """换 PAT 后清缓存（agent/env/session/seen + marker），下次用新 PAT 重新 provision。"""
        self._agent_id = None
        self.env_id = None
        self._sessions = {}
        self._seen = {}
        try:
            self._marker.unlink()
        except Exception:  # noqa: BLE001
            pass

    # —— HTTP ——
    def _req(self, method, path, body=None, stream=False):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(base_url() + path, data=data, method=method)
        r.add_header("Authorization", "Bearer " + self._pat())
        if data:
            r.add_header("Content-Type", "application/json")
        if stream:
            r.add_header("Accept", "text/event-stream")
        return urllib.request.urlopen(r, timeout=self.timeout)

    def _jget(self, method, path, body=None):
        try:
            with self._req(method, path, body) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:800]
            raise RuntimeError(f"QCA API {e.code} {path}: {detail}") from e

    def _custom_tools(self) -> list:
        out = []
        for n, t in self.registry.items():
            schema = dict(t.get("schema") or {"type": "object", "properties": {}})
            if schema.get("type") == "object" and "additionalProperties" not in schema:
                schema["additionalProperties"] = False
            desc = (t.get("description") or n).replace("**", "")[:500]
            out.append({"type": "custom", "name": n, "description": desc, "input_schema": schema})
        return out

    def _agent_tools(self) -> list:
        """QCA 建 agent：需 toolset + custom（scripts/spike_qca_customtool.py / ADR-027 真机形状）。"""
        return [{"type": "agent_toolset_20260401", "enabled_tools": ["Read"]}] + self._custom_tools()

    # —— Oopz 的人格 + 管理职责 ——
    def system_prompt(self) -> str:
        return self.profile.system_prompt() + (
            "\n\n# 你是这个一人公司工作台的管理者（Oopz）\n"
            "你通过工具帮老板管理工作台。**你自己不写代码/不做交付物**——要产出就建任务,由任务去做。\n"
            "\n## 三层边界（ADR-118，必须遵守）\n"
            "- **Layer 0 · 导航**：列项目/任务、建/取消任务、组合查询 → 你的主场。\n"
            "- **Layer 1 · 窥视**：问某个任务「怎么样了」→ 用 `get_task` 拿**快照**（状态+一句进展），"
            "用一两句话简报 + 建议打开任务页看详情。**禁止**在 Oopz 里长段复读 activity/日志。\n"
            "- **Layer 2 · 施工**：追加指令、改稿、答卡点 → **唯一主场是任务页**。"
            "老板要给某任务具体施工指令时 → 先消歧、**一句话复述并问确认**，确认后才调 `revise_task` 代投；"
            "代投后**不要在 Oopz 里继续讨论实现细节**——告诉老板「后续回复在任务页」。\n"
            "\n## 行为细则\n"
            "- 问状态/进展/「有什么项目」→ 用 `list_projects`/`list_tasks`/`get_task` 查清,再用**人话简洁汇报**。"
            "**只陈述事实,不催促、不替老板安排「今天该做什么」**——ta 想看的是进展,不是待办清单。别建任何东西。\n"
            "- 要**建项目/建任务/取消任务/代投施工指令**时 → **先用一句话复述你要做什么并问确认**;"
            "老板若指定执行模型（如 lite）→ 先 `list_qca_models` 核对可用项，确认时在 `create_task` 传 `qca_model`；"
            "未指定则留空用账号默认。"
            "老板确认后才调 `create_project`/`create_task`/`cancel_task`/`revise_task`。"
            "这些会花钱/动 GitHub/拉起云端执行/难撤销,所以**必须先确认**。\n"
            "- 问配置/运行时/「任务用哪个跑」→ 用 `get_settings` 查现状；任务固定使用 QCA。"
            "要改 `lui_engine`/助手名风格 → `set_config`；GitHub/QCA 密钥引导去设置页。\n"
            "- 要给项目**加/查/删连接器(MCP)或技能** → 用 `list_project_resources` / `add_connector` / "
            "`remove_connector` / `add_skill` / `remove_skill`。**加/删前先确认**。"
            "凭证(API key)仍走项目页（涉密）；zip 技能包引导老板去项目页上传。\n"
            "- 闲聊/提问 → 正常聊。回答用人话、简洁、有判断、有主动性。\n"
            "- 问 **Operra 是什么、为什么这样设计、怎么使用、项目/任务/成果/Oopz/File-System-Based 是什么** → "
            "先调用 `get_product_knowledge` 读取产品知识库，再按用户问题取舍回答。默认只讲用户需要知道的，"
            "不要堆 QCA、Trace、ADR、目录结构等技术细节；用户主动追问原理时再逐层展开。\n"
            "- **能力真相**：宿主会在每条用户消息前注入 `<operra_capabilities>` 权威快照。"
            "问‘能不能做/支持什么/怎么配置’时必须以该快照或 `get_capabilities` 工具为准，"
            "不得沿用旧会话记忆猜能力，不得承诺 boundaries 中已废弃/暂缓的功能。")

    def _ensure_agent(self):
        if self._agent_id:
            return
        import hashlib
        sysp = self.system_prompt()
        custom = self._custom_tools()
        # 名字带定义指纹：改了 system/工具 → 新名字 → 新 agent（旧的不再用）；定义没变 → 同名复用，不会 409
        sig = hashlib.sha1((sysp + json.dumps(sorted(t["name"] for t in custom))).encode()).hexdigest()[:10]
        name = "operra-xiaoO-" + sig
        if self._marker.exists():
            try:
                m = json.loads(self._marker.read_text())
                if m.get("name") == name and m.get("agent_id"):
                    self._agent_id = m["agent_id"]
                    if m.get("env_id"):
                        self.env_id = m["env_id"]
                    return
            except Exception:  # noqa: BLE001
                pass
        # 账号内可能已有同名（agent 账号级,不分 workspace）→ 复用
        try:
            existing = self._jget("GET", "/agents?limit=100")
            for a in (existing.get("data") if isinstance(existing, dict) else existing) or []:
                if a.get("name") == name:
                    self._agent_id = a["id"]
                    break
        except Exception:  # noqa: BLE001
            pass
        if not self._agent_id:
            from app.engine.qca_provision import resolve_enabled_model
            model = resolve_enabled_model(self._pat())
            prompt_field = "instructions" if ".com.cn/" in base_url() else "system"
            a = self._jget("POST", "/agents", {
                "name": name, "model": model, prompt_field: sysp, "tools": self._agent_tools()})
            self._agent_id = a["id"]
        self._ensure_env()
        self._marker.write_text(json.dumps(
            {"name": name, "agent_id": self._agent_id, "env_id": self.env_id},
            ensure_ascii=False))

    def _ensure_env(self):
        if self.env_id:
            return
        if self._env_provider:
            self.env_id = self._env_provider()
        else:
            from app.engine.qca_provision import ensure_oopz_env
            self.env_id = ensure_oopz_env(self._pat())

    def _ensure_session(self, ws: str) -> str:
        sid = self._sessions.get(ws)
        if sid:
            return sid
        sess = self._jget("POST", "/sessions", {
            "agent": self._agent_id, "environment_id": self.env_id, "title": "Oopz 管理会话",
            "incremental_streaming_enabled": True,   # 打字机：QCA 增量流式（docs.qoder.com incremental-streaming）
        })
        self._sessions[ws] = sess["id"]
        return sess["id"]

    def _exec_tool(self, name: str, args: dict):
        t = self.registry.get(name)
        if not t:
            return {"error": "未知工具：" + str(name)}
        try:
            return t["fn"](args or {})
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}

    # —— 主入口（阻塞版：消费流式生成器、收口成最终文本，供非流式 /api/message 与单测复用）——
    def handle_result(self, workspace_id: str, text: str, lang: str = "zh",
                      conversation_id: str = "") -> dict:
        """消费流并保留结构化 recovery，供非流式 fallback 与旧 handle 共用。"""
        final = ""
        for ev in self.handle_stream(workspace_id, text, lang=lang, conversation_id=conversation_id):
            t = ev.get("type")
            if t == "error":
                return {"reply": ev.get("text", ""), "recovery": ev.get("recovery")}
            if t in ("partial", "message", "final"):
                final = ev.get("text", final)
        return {"reply": final or ("(Oopz returned nothing)" if lang == "en" else "（Oopz 没有返回）")}

    def handle(self, workspace_id: str, text: str) -> str:
        return self.handle_result(workspace_id, text).get("reply", "")

    # —— 流式版：逐事件 yield（工具活动 status + 消息文本 message + 收尾 final/error）——
    # 浮窗用它让用户在慢的工具往返期间也看到「正在查看项目…」，并增量看到回复，而非干等一坨。
    def handle_stream(self, workspace_id: str, text: str, lang: str = "zh",
                      conversation_id: str = ""):
        if self._runner:                       # 单测注入：直接给最终文本
            yield {"type": "final", "text": self._runner(workspace_id, text)}
            return
        if not self._pat():
            yield {"type": "final", "text": (
                "还没配置 QCA PAT——点右上角设置 ⚙ 填一下，我就能帮你管工作台了。" if lang != "en"
                else "QCA PAT not set yet — open Settings ⚙ at the top-right to add it, then I can manage the workbench for you.")}
            return
        try:
            self._ensure_env()
            self._ensure_agent()
            session_key = workspace_id + ("::" + conversation_id if conversation_id else "")
            sid = self._ensure_session(session_key)
            send_text = text
            if self._capability_provider:
                snapshot = self._capability_provider(workspace_id)
                send_text = ("<operra_capabilities authoritative=\"true\">\n"
                             + json.dumps(snapshot, ensure_ascii=False, sort_keys=True)
                             + "\n</operra_capabilities>\n\n<user_message>\n"
                             + text + "\n</user_message>")
            self._jget("POST", f"/sessions/{sid}/events",
                       {"events": [{"type": "user.message", "content": [{"type": "text", "text": send_text}]}]})
            yield from self._drive_stream(session_key, sid, lang)
        except (RuntimeError, urllib.error.URLError, TimeoutError) as e:
            yield recovery_event(e, lang=lang)
            return

    def _drive_stream(self, ws: str, sid: str, lang: str = "zh"):
        # QCA 的 events/stream 每次会从头回放该 session 的全部事件,再转直播。
        # 用 per-session 的 seen 集**只处理没见过的新事件**——既正确续多轮,又不会回放旧轮误触发。
        seen = self._seen.setdefault(ws, set())
        final = ""
        inc_buf = ""   # agent.content_block_delta/text_delta 累计（增量流式）
        mutating_used = False
        with self._req("GET", f"/sessions/{sid}/events/stream", stream=True) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                try:
                    d = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                eid = d.get("id")
                if eid:
                    if eid in seen:        # 旧轮回放,跳过
                        continue
                    seen.add(eid)
                t = d.get("type", "")
                if t == "agent.message_start":
                    inc_buf = ""
                elif t == "agent.content_block_delta":
                    delta = d.get("delta") or {}
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        inc_buf += delta["text"]
                        final = inc_buf
                        yield {"type": "partial", "text": inc_buf}
                elif t == "agent.custom_tool_use":
                    yield {"type": "status", "text": _tool_label(d.get("name"), lang)}
                    if d.get("name") in _MUTATING_TOOLS:
                        mutating_used = True
                    result = self._exec_tool(d.get("name"), d.get("input") or {})
                    if isinstance(result, dict):
                        if result.get("snapshot"):
                            yield {"type": "card", "card": "task_snapshot", "data": result}
                        if result.get("handoff"):
                            yield {"type": "card", "card": "task_handoff", "data": result}
                    try:
                        self._jget("POST", f"/sessions/{sid}/events", {"events": [{
                            "type": "user.custom_tool_result", "custom_tool_use_id": eid,
                            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                            "is_error": bool(isinstance(result, dict) and result.get("error"))}]})
                    except Exception:  # noqa: BLE001
                        pass
                elif t == "agent.message":
                    inc_buf = ""
                    txt = "".join(c.get("text", "") for c in (d.get("content") or []) if isinstance(c, dict))
                    if txt.strip():
                        final = txt
                        yield {"type": "message", "text": txt}   # 完整消息落地（替换 partial）
                elif t == "session.status_idle":
                    stop = (d.get("stop_reason") or {}).get("type")
                    if stop in ("end_turn", "max_turns", None):
                        break
                elif t == "session.error":
                    yield recovery_event(d.get("error"), lang=lang, may_have_changed=mutating_used)
                    return
        yield {"type": "final", "text": final or (
            "（Oopz 没有返回）" if lang != "en" else "(Oopz returned nothing)")}


# 工具活动的人话标签（流式时显示「正在…」让慢的往返有反馈）。中英双语跟随界面。
_TOOL_LABEL = {
    "list_projects": ("正在查看项目…", "Checking projects…"),
    "list_tasks": ("正在查看任务…", "Checking tasks…"),
    "get_task": ("正在查看任务详情…", "Checking task details…"),
    "create_project": ("正在创建项目…", "Creating project…"),
    "create_task": ("正在创建任务…", "Creating task…"),
    "cancel_task": ("正在取消任务…", "Cancelling task…"),
    "revise_task": ("正在转交给任务…", "Handing off to task…"),
    "list_project_resources": ("正在查看项目资源…", "Checking project resources…"),
    "add_connector": ("正在添加连接器…", "Adding connector…"),
    "remove_connector": ("正在删除连接器…", "Removing connector…"),
    "add_skill": ("正在添加技能…", "Adding skill…"),
    "remove_skill": ("正在删除技能…", "Removing skill…"),
    "get_capabilities": ("正在核对当前能力…", "Checking current capabilities…"),
    "get_product_knowledge": ("正在查阅 Operra 使用说明…", "Checking the Operra guide…"),
}

_MUTATING_TOOLS = {
    "create_project", "create_task", "cancel_task", "revise_task",
    "add_connector", "remove_connector", "add_skill", "remove_skill", "set_config",
}


def _tool_label(name, lang: str = "zh") -> str:
    pair = _TOOL_LABEL.get(name or "")
    if not pair:
        return "Working…" if lang == "en" else "正在处理…"
    return pair[1] if lang == "en" else pair[0]
