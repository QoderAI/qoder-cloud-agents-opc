"""QCA（Qoder Cloud Agents）引擎适配器。

实测验证：Agent + Environment + Session + Event(SSE) 链路（见 docs/05 §3）。
仅用标准库（urllib）。事件翻译遵循 docs/05 §3.1 的映射表。
"""
from __future__ import annotations
import json
import urllib.request
import urllib.error
import urllib.parse
from typing import Iterator, Optional

from app.engine import resilience as R
from app.engine.qca_endpoint import base_url
from .adapter import AgentRuntimeAdapter, RunSpec, RunEvent, EngineCapabilities


class QcaAdapter(AgentRuntimeAdapter):
    id = "cloud_qca"

    def __init__(self, pat: str, agent_id: str, environment_id: str, model: str = "ultimate",
                 api_base: Optional[str] = None):
        self.pat = pat
        self.agent_id = agent_id
        self.environment_id = environment_id
        self.model = model
        self.api_base = (api_base or base_url()).rstrip("/")
        # 续传去重：QCA 的 events/stream 每轮回放整段 history，按已见事件 id 去重，
        # 只处理新事件——既能多轮续接同一会话（保上下文），又不会重放旧轮误触发收尾。
        self._seen: dict = {}   # session_id -> set(已处理事件 id)
        self._stream_after: dict = {}   # session_id -> 续传前最后一条云端 event id（SSE 从其后读，免回放）
        self.last_inject_error: Optional[str] = None   # 最近一次资源注入失败原因（供上层提示用户，不阻断任务）

    # —— HTTP 辅助 ——
    def _req(self, method: str, path: str, body: Optional[dict] = None, stream: bool = False):
        url = self.api_base + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.pat}")
        req.add_header("Content-Type", "application/json")
        if stream:
            req.add_header("Accept", "text/event-stream")
        return urllib.request.urlopen(req, timeout=180)

    # —— 接口实现 ——
    def capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            streaming=True, hitl="inline", plan_exposed=False, pause_resume=False,
            artifact_kinds=["file", "text"], concurrency="elastic",
            local_fs_access=False, always_on=True, billing="platform", resumable=True,
        )

    def health(self) -> bool:
        try:
            with self._req("GET", "/agents?limit=1") as r:
                return r.status == 200
        except urllib.error.URLError:
            return False

    # —— Deployments：云端定时任务（生产时钟在 QCA，不依赖 Operra 进程常驻）——
    def create_deployment(self, body: dict) -> dict:
        with self._req("POST", "/deployments", body) as r:
            return json.loads(r.read())

    def update_deployment(self, deployment_id: str, changes: dict) -> dict:
        # QCA 按 CMA 约定使用 POST merge-patch，不是 PATCH。
        with self._req("POST", f"/deployments/{deployment_id}", changes) as r:
            return json.loads(r.read())

    def pause_deployment(self, deployment_id: str) -> dict:
        with self._req("POST", f"/deployments/{deployment_id}/pause") as r:
            return json.loads(r.read())

    def unpause_deployment(self, deployment_id: str) -> dict:
        with self._req("POST", f"/deployments/{deployment_id}/unpause") as r:
            return json.loads(r.read())

    def run_deployment(self, deployment_id: str) -> dict:
        with self._req("POST", f"/deployments/{deployment_id}/run") as r:
            return json.loads(r.read())

    def archive_deployment(self, deployment_id: str) -> dict:
        with self._req("POST", f"/deployments/{deployment_id}/archive") as r:
            return json.loads(r.read())

    def get_deployment(self, deployment_id: str) -> dict:
        with self._req("GET", f"/deployments/{deployment_id}") as r:
            return json.loads(r.read())

    def list_deployment_runs(self, deployment_id: str, *, limit: int = 100,
                             triggered_after: Optional[str] = None, page: Optional[str] = None) -> dict:
        query = {"limit": max(1, min(100, int(limit)))}
        if triggered_after:
            query["triggered_after"] = triggered_after
        if page:
            query["page"] = page
        path = f"/deployments/{deployment_id}/runs?{urllib.parse.urlencode(query)}"
        with self._req("GET", path) as r:
            return json.loads(r.read())

    def start_run(self, spec: RunSpec) -> str:
        # 一个 Run = 一个 Session
        # 注：QCA Beta API 已变更——`agent` 现为字符串 id（旧版 `{"id":...}` 会 400）。
        # 动态注入用户资源（实测字段，见 docs/05 §9）：
        #   凭证/env → session `environment_variables`（KEY=VAL 换行串，每任务隔离）
        #   MCP / skill 引用 → agent `mcp_servers` / `skills`（每任务运行时复用的 agent 对象）
        self._inject_agent_resources(spec.mcp, spec.skills)
        body = {
            "agent": self.agent_id,
            "environment_id": self.environment_id,
            "title": spec.goal[:80],
            "incremental_streaming_enabled": True,   # 打字机流式（ADR-114）：拿 text_delta 增量块
        }
        if spec.env:
            body["environment_variables"] = "\n".join(f"{k}={v}" for k, v in spec.env.items())
        # QCA 默认模式：把用户的 GitHub 仓库作为 session 资源挂上，sandbox 启动时自动 clone（ADR-025）
        repo = (spec.engine_opts or {}).get("github_repository")
        if repo and repo.get("url") and repo.get("token"):
            body["resources"] = [{
                "type": "github_repository", "url": repo["url"],
                "authorization_token": repo["token"],
                "mount_path": repo.get("mount_path", "/workspace/repo"),
            }]
        with self._req("POST", "/sessions", body) as r:
            sess = json.loads(r.read())
        run_id = sess["id"]
        # 注入人格：QCA 复用预建 agent 的 system，故把人格作为首条消息的前缀框定
        # （便携做法；未来可改为按 workspace 维护专属 agent 的 system 字段）。
        text = spec.goal
        if spec.instructions:
            text = f"{spec.instructions}\n\n——\n现在的任务：{spec.goal}"
        # 首条 user.message 启动 turn
        self._req("POST", f"/sessions/{run_id}/events", {
            "events": [{"type": "user.message",
                        "content": [{"type": "text", "text": text}]}]
        }).read()
        return run_id

    def resume_run(self, session_id: str, spec: RunSpec) -> str:
        """**续传**：复用已有 session 发新指令（改稿/重开/追加），保留整段对话上下文。
        不新建 session、不重发人格/SPEC（会话里已有）；只把最新指令作为新一轮 user.message。
        资源(mcp/skill)幂等重注入。失败（如会话已被回收）由上层退回 start_run 新建。

        **重启安全**：每次续传都从云端把会话已有事件 id 灌进 seen（不靠内存跨重启存活）——
        即便服务器在两轮之间重启，回放的旧轮也会被正确跳过，不会重复处理。

        **必须翻页拉全**（bug 修复 2026-07-02）：列表端点默认 asc（最旧在前）、limit 上限 1000；
        以前只拉一页 limit=500——会话事件一超 500，**最新的尾巴不在基线里**，流回放时把
        上一轮最后几条消息当新事件重新叙述（用户看到旧消息瞬间重现）。现按 has_more/last_id
        游标翻到底。
        """
        last_event_id = None
        try:
            seen = self._seen.setdefault(session_id, set())
            after = None
            for _ in range(100):   # 防御上限：100 页 × 1000 = 10 万事件，远超正常会话
                path = f"/sessions/{session_id}/events?limit=1000&order=asc"
                if after:
                    path += f"&after_id={after}"
                with self._req("GET", path) as r:
                    page = json.loads(r.read())
                data = page.get("data") or []
                for e in data:
                    if e.get("id"):
                        seen.add(e["id"])
                        last_event_id = e["id"]
                if not page.get("has_more") or not data:
                    break
                after = page.get("last_id") or data[-1].get("id")
                if not after:
                    break
            if last_event_id:
                self._stream_after[session_id] = last_event_id
        except (urllib.error.HTTPError, urllib.error.URLError):
            pass   # 取不到 → 退回纯内存 seen（最坏=重启后重放旧轮，旧行为）
        self._inject_agent_resources(spec.mcp, spec.skills)
        self._req("POST", f"/sessions/{session_id}/events", {
            "events": [{"type": "user.message",
                        "content": [{"type": "text", "text": spec.goal}]}]
        }).read()
        return session_id

    def stream_events(self, run_id: str, after_id: Optional[str] = None) -> Iterator[RunEvent]:
        """SSE → 归一化 RunEvent，直到 turn 收尾（docs/05 §3.1 映射）。

        after_id: 从某事件之后续传（HITL 确认后恢复用），避免重放历史。
        action_required 事件的 data 带 {tool_use_ids, after_id} 供 confirm + 恢复。
        """
        last_msg = ""
        last_id: Optional[str] = after_id
        pending_confirm: list[str] = []
        inc_buf = ""   # 增量流式（ADR-114）：正在生成中的 assistant 消息累计文本
        seen = self._seen.setdefault(run_id, set())   # 跨轮去重（续传时跳过旧轮回放）
        path = f"/sessions/{run_id}/events/stream"
        if after_id:
            path += f"?after_id={after_id}"
        resp = self._req("GET", path, stream=True)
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
                last_id = eid
                if eid in seen:        # 旧轮回放 → 跳过（含旧的 status_idle，避免提前收尾）
                    continue
                seen.add(eid)
            cursor = {"event_id": eid} if eid else {}
            t = d.get("type", "")
            if t == "session.status_running":
                yield RunEvent("status", "running", {"engine": self.id, **cursor})
            elif t == "agent.thinking":
                yield RunEvent("step", "（思考中…）", cursor)
            elif t == "agent.tool_use":
                ask = d.get("evaluated_permission") == "ask"
                if ask and d.get("id"):
                    pending_confirm.append(d["id"])
                suffix = "（待你确认）" if ask else ""
                yield RunEvent("step", f"请求使用工具 {d.get('name')}{suffix}",
                               {"input": _short(d.get("input")), **cursor})
            elif t == "agent.tool_result":
                # 透出 tool_result 内容片段 + is_error，供 Dispatcher 做 hollow_success 检测
                # （ADR-012 §8.5：沙箱不可用导致的空壳 end_turn 要当作可重试故障）。
                content = _text_of(d.get("content"))
                yield RunEvent("log", "工具返回",
                               {"content": content[:300], "is_error": bool(d.get("is_error")), **cursor})
            elif t == "agent.message_start":
                inc_buf = ""   # 新一条 assistant 消息开始 → 重置累计
            elif t == "agent.content_block_delta":
                delta = d.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    inc_buf += delta["text"]
                    yield RunEvent("partial", R.sanitize(inc_buf), cursor)   # 全量替换语义：携带到目前为止的累计文本
            elif t == "agent.message":
                inc_buf = ""
                last_msg = R.sanitize(_text_of(d.get("content")))
                if (last_msg or "").strip().lower() in ("turn cancelled", "turn canceled"):
                    continue   # 平台取消的占位消息，等 status_idle 的 stop_reason 处理
                # 任务页对话气泡即主界面：不截断 agent 正文（旧 [:2000] 会把长报告腰斩）
                if last_msg:
                    yield RunEvent("step", last_msg, cursor)
            elif t == "session.error":
                yield RunEvent("error", d.get("error", "unknown error"),
                               {"code": d.get("code"), **cursor})
                return
            elif t == "session.status_idle":
                stop = (d.get("stop_reason") or {}).get("type", "")
                if stop == "requires_action":
                    ids = d.get("event_ids") or pending_confirm
                    pending_confirm = []
                    # 不关闭 SSE：yield 后继续读同一条流，确认走 confirm_tool（带外 POST），
                    # 续跑的事件会从同一条流到达，直到 end_turn。
                    yield RunEvent("action_required", "需要你确认工具调用",
                                   {"tool_use_ids": ids, "after_id": last_id, **cursor})
                    continue
                if stop == "error":
                    yield RunEvent("error", "turn ended with error", cursor)
                    return
                # end_turn / cancel / max_turns
                yield RunEvent("done", last_msg, {"stop_reason": stop, **cursor})
                return

    def confirm_tool(self, run_id: str, tool_use_id: str, allow: bool = True,
                     deny_message: Optional[str] = None) -> None:
        """HITL：回灌工具确认（allow/deny），turn 随后继续。"""
        ev: dict = {"type": "user.tool_confirmation", "tool_use_id": tool_use_id,
                    "result": "allow" if allow else "deny"}
        if not allow and deny_message:
            ev["deny_message"] = deny_message
        self._req("POST", f"/sessions/{run_id}/events", {"events": [ev]}).read()

    # —— 幂等置备用的原语（ADR-012 §8.2）——
    def list_agents(self) -> list:
        with self._req("GET", "/agents?limit=100") as r:
            return json.loads(r.read()).get("data") or []

    def create_agent(self, name: str, system: str = "", tools: Optional[list] = None,
                     model: str = "ultimate") -> dict:
        prompt_field = "instructions" if ".com.cn/" in self.api_base else "system"
        body = {"name": name, "model": model, prompt_field: system or "You are a helpful assistant.",
                "tools": tools or [{"type": "agent_toolset_20260401",
                                    "enabled_tools": ["Bash", "Read", "Write", "Edit", "Glob", "Grep"]}]}
        with self._req("POST", "/agents", body) as r:
            return json.loads(r.read())

    # —— 配置应用（ADR-018）：改远端 agent 对象 + Files API ——
    def get_agent(self) -> dict:
        with self._req("GET", f"/agents/{self.agent_id}") as r:
            return json.loads(r.read())

    def update_agent(self, changes: dict) -> dict:
        """GET 当前 agent → 合并 changes → PUT 回（带 version，乐观并发）。
        实测：PATCH 405 不支持；PUT 需 version。去掉服务端托管字段以免被拒。"""
        cur = self.get_agent()
        body = {**cur, **changes, "version": cur.get("version")}
        for k in ("id", "type", "created_at", "updated_at", "archived", "archived_at"):
            body.pop(k, None)
        with self._req("PUT", f"/agents/{self.agent_id}", body) as r:
            return json.loads(r.read())

    # —— 动态资源注入（实测形状，docs/05 §9）——
    @staticmethod
    def _norm_mcp(mcp: Optional[list]) -> list:
        """归一 MCP 资源 → QCA agent.mcp_servers 形状 `{name, type:"url", url[, headers]}`。
        云沙箱只能接远程 MCP，故仅取带 url 的服务器（本地 stdio MCP 无意义、跳过）。
        **鉴权透传**：保留 `headers`（如 `{"Authorization":"Bearer …"}`，实测 QCA 原样接收）。"""
        out = []
        for m in (mcp or []):
            url = m.get("url")
            if m.get("name") and url:
                entry = {"name": m["name"], "type": "url", "url": url}
                headers = m.get("headers")
                if isinstance(headers, dict) and headers:
                    entry["headers"] = headers
                out.append(entry)
        return out

    @staticmethod
    def _norm_skills(skills: Optional[list]) -> list:
        """归一技能引用 → QCA agent.skills 形状 `{type, skill_id}`（type ∈ qoder/custom）。"""
        out = []
        for s in (skills or []):
            sid = s.get("skill_id")
            if sid:
                out.append({"type": s.get("type", "custom"), "skill_id": sid})
        return out

    def _inject_agent_resources(self, mcp: Optional[list], skills: Optional[list]) -> None:
        """把 MCP/技能引用注入到（每任务复用的）agent 对象。仅在有资源时发起 PUT，
        无资源则零额外请求；注入失败不阻断任务（降级为不带这些资源照常跑），
        但失败原因记在 `last_inject_error`，由上层写进任务活动流让用户知情。"""
        self.last_inject_error = None
        changes: dict = {}
        norm_mcp = self._norm_mcp(mcp)
        norm_skills = self._norm_skills(skills)
        if norm_mcp:
            changes["mcp_servers"] = norm_mcp
        if norm_skills:
            changes["skills"] = norm_skills
        if not changes:
            return
        try:
            self.update_agent(changes)
            if norm_mcp:
                self._ensure_env_allows_mcp()
        except (urllib.error.HTTPError, urllib.error.URLError, KeyError) as e:
            # 注入是尽力而为：失败时任务仍以基础能力运行，不让配置问题挡住交付
            self.last_inject_error = f"{type(e).__name__}: {e}"

    def _ensure_env_allows_mcp(self) -> None:
        """MCP 需 environment 放行（实测 config.networking.allow_mcp_servers 默认 false）。"""
        with self._req("GET", f"/environments/{self.environment_id}") as r:
            env = json.loads(r.read())
        cfg = env.get("config") or {}
        net = cfg.get("networking") or {}
        if net.get("allow_mcp_servers") is True:
            return
        net["allow_mcp_servers"] = True
        cfg["networking"] = net
        body = {**env, "config": cfg, "version": env.get("version")}
        for k in ("id", "type", "created_at", "updated_at", "archived_at"):
            body.pop(k, None)
        self._req("PUT", f"/environments/{self.environment_id}", body).read()

    def upload_file(self, name: str, content: str) -> dict:
        """Files API multipart 上传（实测 POST /files 为 multipart）。"""
        boundary = "----operraBoundary7MA4YWxkTrZu0gW"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
            f"{content}\r\n--{boundary}--\r\n"
        ).encode("utf-8")
        req = urllib.request.Request(self.api_base + "/files", data=body, method="POST")
        req.add_header("Authorization", f"Bearer {self.pat}")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def delete_file(self, name: str) -> bool:
        """按名在 Files 列表里找到 id → DELETE。"""
        with self._req("GET", "/files?limit=100") as r:
            files = json.loads(r.read()).get("data") or []
        fid = next((f["id"] for f in files if f.get("name") == name or f.get("filename") == name), None)
        if not fid:
            return False
        self._req("DELETE", f"/files/{fid}").read()
        return True

    # —— 自定义技能：注册到 QCA 拿 skill_id（实测 POST /skills 收 .zip{SKILL.md}）——
    def upload_skill_zip(self, zip_bytes: bytes, filename: str = "skill.zip") -> dict:
        """直接上传一个**技能 zip 包**（内含 `SKILL.md` + 可选脚本/模板/参考文件）。
        返回含 `id`/`name`/`description` 的 dict（name/description 由 QCA 从 SKILL.md frontmatter 读出）。"""
        boundary = "----operraSkillBoundary7MA4YWxkTrZu"
        if not filename.lower().endswith(".zip"):
            filename += ".zip"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: application/zip\r\n\r\n"
        ).encode("utf-8") + zip_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
        req = urllib.request.Request(self.api_base + "/skills", data=body, method="POST")
        req.add_header("Authorization", f"Bearer {self.pat}")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def upload_skill(self, name: str, instructions: str, description: str = "") -> dict:
        """把一段 playbook 打成 `SKILL.md`（YAML frontmatter + 正文）→ zip → 上传。
        返回含 `id`（skill_id）的 dict，供 agent.skills 以 `{type:"custom", skill_id}` 引用。"""
        import io as _io
        import zipfile as _zip
        skill_md = (f"---\nname: {name}\ndescription: {description or name}\n---\n\n{instructions}\n")
        buf = _io.BytesIO()
        with _zip.ZipFile(buf, "w") as z:
            z.writestr("SKILL.md", skill_md)
        return self.upload_skill_zip(buf.getvalue(), filename=f"{name}.zip")

    def list_skills(self) -> list:
        with self._req("GET", "/skills?limit=100") as r:
            return json.loads(r.read()).get("data") or []

    def delete_skill(self, skill_id: str) -> bool:
        try:
            self._req("DELETE", f"/skills/{skill_id}").read()
            return True
        except urllib.error.HTTPError:
            return False

    def list_environments(self) -> list:
        with self._req("GET", "/environments?limit=100") as r:
            return json.loads(r.read()).get("data") or []

    def create_environment(self, name: str) -> dict:
        # unrestricted：任务经常要抓网页/装依赖（与 app/engine/qca_provision.py 口径一致，ADR-115 实测网络通）
        body = {"name": name, "config": {"type": "cloud", "networking": {"type": "unrestricted"}}}
        with self._req("POST", "/environments", body) as r:
            return json.loads(r.read())

    def provide_input(self, run_id: str, text: str) -> None:
        self._req("POST", f"/sessions/{run_id}/events", {
            "events": [{"type": "user.message",
                        "content": [{"type": "text", "text": text}]}]
        }).read()

    def cancel(self, run_id: str) -> None:
        self._req("POST", f"/sessions/{run_id}/cancel", {}).read()


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _short(x, n: int = 120) -> str:
    s = json.dumps(x, ensure_ascii=False) if x is not None else ""
    return s[:n]
