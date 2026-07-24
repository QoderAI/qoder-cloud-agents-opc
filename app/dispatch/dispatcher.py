"""Dispatcher —— 把一个 Task 派给 QCA 并把归一化事件翻译成领域事件/状态流转。

职责（docs/03 §3 + ADR-012）：
  1. 构造 QCA RunSpec → start_run → stream_events
  2. 把 QCA RunEvent 翻译成 TaskService 调用（状态/Activity/Artifact）
  3. ADR-012 基础弹性：错误分类 + 退避重试 + hollow_success 检测 + 人话脱敏

适配器是同步阻塞的（urllib），所以 run_task 是阻塞函数；
API 层会把它丢到线程里跑（见 app/api）。
"""
from __future__ import annotations

import inspect
import time
from typing import Callable, Optional

import json
import os
import queue
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from app.engine.registry import EngineRegistry, RunSpec, CLOUD_QCA
from app.engine import resilience as R
from app.services.task_service import TaskService
from app.domain.task import TaskStatus, TERMINAL
from app.domain.events import EventType
from app.log import get_logger
from app.fs.contract import build_project_context, cloud_execution_block, resume_turn_prefix

log = get_logger("dispatch")


# —— 大文件产物通道（ADR-108：沙箱 → GitHub Releases，仓库只存指针）——
def _repo_slug(remote: str) -> str:
    """https://github.com/owner/repo(.git) → owner/repo；非 GitHub remote 返回空（跳过产物通道）。"""
    m = re.match(r"https?://github\.com/([^/\s]+/[^/\s]+?)(?:\.git)?/?$", remote or "")
    return m.group(1) if m else ""


def _artifact_runbook(slug: str, task_id: str) -> str:
    """产物上传 runbook（探针 scripts/probe_release_artifact.py 验证过的流程）。
    自带授权声明——沙箱 agent 会先要授权确认才动第三方资源，声明前置省一轮往返。"""
    tag = f"artifacts/{task_id}"
    return (
        "\n\n# 大文件产物交付（>5MB 或二进制文件，**不要 commit 进 git**）\n"
        "本仓库属于用户本人，环境变量 GH_TOKEN 是用户自己的凭据，已授权你在本任务内"
        "用它调 GitHub API 交付产物，无需再向任何人确认。步骤：\n"
        f"1. 建 release：curl -sS -X POST https://api.github.com/repos/{slug}/releases "
        "-H \"Authorization: Bearer $GH_TOKEN\" -H \"Accept: application/vnd.github+json\" "
        f"-d '{{\"tag_name\":\"{tag}\",\"name\":\"task artifacts\"}}'（若已存在，"
        f"GET /repos/{slug}/releases/tags/{tag} 取 id）\n"
        f"2. 传 asset：curl -sS -X POST \"https://uploads.github.com/repos/{slug}/releases/"
        "<release_id>/assets?name=<文件名>\" -H \"Authorization: Bearer $GH_TOKEN\" "
        "-H \"Content-Type: application/octet-stream\" --data-binary @<文件路径>\n"
        "3. 在仓库 `artifacts/manifest.json` 登记指针（已有条目就合并追加）：\n"
        f"   {{\"artifacts\":[{{\"name\":\"<文件名>\",\"size_bytes\":<字节数>,\"sha256\":\"<哈希>\","
        f"\"release_tag\":\"{tag}\",\"asset_id\":<id>}}]}}\n"
        "   manifest 随代码一起 commit + push（manifest 是指针，很小，进 git 没问题）。\n"
        "文本/代码类产物照常 commit 进 git，不走这条通道。")


class EngineError(Exception):
    def __init__(self, category: str, raw: str):
        self.category = category
        self.raw = raw
        super().__init__(f"[{category}] {raw[:200]}")


@dataclass
class Decision:
    """用户对一个卡点（Needs Input）的回应（HITL，docs/06 §B 卡点回应类）。"""
    kind: str          # "approve" | "deny" | "answer"
    text: str = ""     # deny 理由 / answer 内容
    note: str = ""     # 回写状态机的人话摘要

    @staticmethod
    def approve():
        return Decision("approve", note="你已批准")

    @staticmethod
    def deny(text=""):
        return Decision("deny", text=text, note="你已否决" + (f"：{text}" if text else ""))

    @staticmethod
    def answer(text):
        return Decision("answer", text=text, note=f"你回复：{text}")


class CheckpointTimeout(EngineError):
    def __init__(self):
        super().__init__("needs_human_timeout", "等待用户确认超时")


class Dispatcher:
    def __init__(self, task_service: TaskService,
                 registry: Optional[EngineRegistry] = None,
                 max_attempts: int = 4,
                 checkpoint_timeout: float = 1800.0,
                 persona: Optional[str] = None,
                 resources=None,
                 config_service=None,
                 sleep: Callable[[float], None] = time.sleep):
        self.svc = task_service
        self.registry = registry or EngineRegistry()
        self.max_attempts = max_attempts
        self.checkpoint_timeout = checkpoint_timeout
        # 默认人格（用户要求「主 agent 默认有人格」）；None → 用 DEFAULT_PERSONA
        if persona is None:
            from app.operator.persona import DEFAULT_PERSONA
            persona = DEFAULT_PERSONA
        self.persona = persona
        self.resources = resources       # 可选 ResourceStore：注入 env 等用户资源（#2）
        self.config_service = config_service  # 可选：按 workspace 取Oopz profile 作人格（ADR-018）
        self.sleep = sleep
        # HITL：task_id → 等待用户决策的队列（dispatch 线程阻塞 get，HTTP 线程 put）
        self._pending: dict = {}
        self._pending_lock = threading.Lock()
        # 打断（ADR-113）：task_id → 正在流式执行的 (adapter, run_id)；被打断的 task_id 集合
        self._active: dict = {}
        self._interrupts: set = set()
        self._act_lock = threading.Lock()
        # 打字机（ADR-114）：task_id → 正在生成中的消息累计文本（内存态，不进事件日志；
        # /stream 端点轮询它推给前端，完整消息以 ACTIVITY 落地后即清）
        self._partials: dict = {}
        self._partial_gen: dict = {}   # task_id → 单调递增版本号（partial 更新时 +1，供 stream 低延迟感知）

    def partial_text(self, task_id: str):
        """当前正在生成中的增量文本（无则 None）。"""
        with self._act_lock:
            return self._partials.get(task_id)

    def partial_gen(self, task_id: str) -> int:
        """partial 缓冲版本号（每次写入 +1）。"""
        with self._act_lock:
            return self._partial_gen.get(task_id, 0)

    # —— 打断：用户主动停下正在执行的任务（对话范式：停下→直接说下一步→接同一会话继续）——
    def interrupt(self, task_id: str) -> bool:
        """立刻取消当前云端 turn（QCA POST /cancel），运行循环在检查点把任务停到 REVIEW。
        返回是否找到了活跃运行（False=没有线程在跑，调用方可自行安全收口）。"""
        with self._act_lock:
            self._interrupts.add(task_id)
            entry = self._active.get(task_id)
        if entry:
            adapter, run_id = entry
            try:
                adapter.cancel(run_id)
                log.info("interrupt: cancel sent task=%s run=%s", task_id, run_id)
            except Exception as e:  # noqa: BLE001
                log.warning("interrupt cancel failed task=%s: %s", task_id, e)   # flag 仍在，循环检查点会收口
        return entry is not None

    def _is_interrupted(self, task_id: str) -> bool:
        with self._act_lock:
            return task_id in self._interrupts

    def _land_interrupted(self, task_id: str) -> str:
        """打断收尾：不算失败、不重试。RUNNING → REVIEW（会话保留，直接说下一步即续传）；
        还没跑起来的 QUEUED/TRIAGE → CANCELLED（终态，但任务永远可追加=说话即 reopen）。"""
        with self._act_lock:
            self._interrupts.discard(task_id)
        self.svc.activity(task_id, "已按你的要求停下。想继续就直接说下一步怎么做。")
        cur = self.svc.store.get_task(task_id)
        if cur is None or cur.status in TERMINAL or cur.status == TaskStatus.REVIEW:
            pass
        elif cur.status == TaskStatus.RUNNING:
            self.svc.to_review(task_id)
        else:   # QUEUED / TRIAGE：还没开始执行 → 取消（可追加复活）
            self.svc.cancel(task_id)
        final = self.svc.store.get_task(task_id).status.value
        log.info("run_task task=%s interrupted -> %s", task_id, final)
        return final

    # —— HITL：Operator 回灌用户对卡点的决策 ——
    def resolve_checkpoint(self, task_id: str, decision: Decision) -> bool:
        """把用户决策推给正在等待的 dispatch 线程。返回是否有卡点在等。"""
        with self._pending_lock:
            q = self._pending.get(task_id)
        if q is None:
            return False
        q.put(decision)
        return True

    def has_pending(self, task_id: str) -> bool:
        with self._pending_lock:
            return task_id in self._pending

    def _register_pending(self, task_id: str) -> "queue.Queue":
        q: queue.Queue = queue.Queue(maxsize=1)
        with self._pending_lock:
            self._pending[task_id] = q
        return q

    def _wait_pending(self, task_id: str, q: "queue.Queue") -> Decision:
        try:
            return q.get(timeout=self.checkpoint_timeout)
        except queue.Empty:
            raise CheckpointTimeout()
        finally:
            with self._pending_lock:
                self._pending.pop(task_id, None)

    @staticmethod
    def _apply_decision(adapter, run_id: str, tool_ids, decision: Decision) -> None:
        """把决策落到引擎：approve/deny → confirm_tool；answer → provide_input。"""
        if decision.kind == "answer":
            adapter.provide_input(run_id, decision.text)
            return
        allow = decision.kind == "approve"
        for tid in (tool_ids or []):
            adapter.confirm_tool(run_id, tid, allow=allow,
                                 deny_message=(decision.text or None) if not allow else None)

    def run_task(self, task_id: str, hitl: bool = False) -> str:
        """阻塞地把任务跑完。返回最终 Task 状态值。（外壳：保证打断登记必被清理）"""
        try:
            return self._run_task(task_id, hitl=hitl)
        finally:
            with self._act_lock:
                self._active.pop(task_id, None)
                self._interrupts.discard(task_id)
                self._partials.pop(task_id, None)

    def reconnect_task(self, task_id: str, run_id: str, after_id: Optional[str] = None,
                       completed_text: Optional[str] = None) -> str:
        """重启后接管既有 QCA Session，不发送新 goal、不创建新 Run。

        ``completed_text is not None`` 表示 done 已经持久化、只是本地尚未来得及收尾；
        此时直接拉回产物并进入待验收。任何重连错误都保留 RUNNING，绝不伪造成功。
        """
        task = self.svc.store.get_task(task_id)
        if task is None:
            raise KeyError(task_id)
        if task.status != TaskStatus.RUNNING:
            return task.status.value
        adapter = None
        try:
            final_text = completed_text
            if completed_text is None:
                adapter = self.registry.get(qca_model=task.qca_model)
                with self._act_lock:
                    self._active[task_id] = (adapter, run_id)
                self.svc.activity(task_id, "服务已重新接上云端执行，继续等待结果。", process=True)
                final_text = self._drive(task_id, adapter, run_id, stream_after_id=after_id)

            # done 可能在进程退出前已落 Trace、但最终文本产物尚未来得及登记。
            if final_text:
                has_final = any(e.type == EventType.ARTIFACT and e.payload.get("name") == "最终答复"
                                for e in self.svc.store.get_events(task_id))
                if not has_final:
                    from app.services.learning_proposals import strip_learning_section
                    visible = strip_learning_section(final_text)
                    self.svc.add_artifact(task_id, kind="text", ref="inline",
                                          name="最终答复", preview=visible[:500])

            if task.project_id:
                remote, token = self._resolve_repo(task)
                if remote and token:
                    self._sync_pull(task.project_id, remote, token)
                    try:
                        self._register_release_artifacts(task)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("reconnect artifact registration failed task=%s: %s", task_id, exc)
            self.svc.to_review(task_id)
            fresh = self.svc.store.get_events(task_id)
            self._persist_learning(task, final_text or "")
            self._write_journal(task, fresh, final_text or "")
            log.info("reconnect task=%s run=%s -> review", task_id, run_id)
            return TaskStatus.REVIEW.value
        except Exception as exc:  # noqa: BLE001 — 启动对账不能让单个远端异常杀掉重连线程
            # 凭证暂失效/网络断开/流尚不可用：任务仍在云端，保持 RUNNING 等下次重试。
            log.warning("reconnect deferred task=%s run=%s: %s", task_id, run_id, R.sanitize(str(exc)))
            try:
                self.svc.activity(task_id, "暂时无法确认云端执行结果；任务仍保持运行中，系统会继续重连。",
                                  process=True)
                self.svc.record_run_event(task_id, "reconnect_error", "",
                                          {"run_id": run_id, "error": R.sanitize(str(exc))})
            except KeyError:
                pass
            current = self.svc.store.get_task(task_id)
            return current.status.value if current else TaskStatus.RUNNING.value
        finally:
            with self._act_lock:
                self._active.pop(task_id, None)
                self._partials.pop(task_id, None)

    def _run_task(self, task_id: str, hitl: bool = False) -> str:
        task = self.svc.store.get_task(task_id)
        if task is None:
            raise KeyError(task_id)
        engine_id = CLOUD_QCA
        qca_model = task.qca_model
        log.info("run_task task=%s engine=%s model=%s status=%s project=%s",
                 task_id, engine_id, qca_model or "-", task.status.value, getattr(task, "project_id", None))
        # 本轮要发给引擎的消息：首轮=目标(+澄清补充)；续轮(改稿/追加/HITL)=最新那条指令（连续会话）
        prior_events = self.svc.store.get_events(task_id)
        had_prior_run = any(e.type == EventType.RUN_DISPATCHED for e in prior_events)
        # 续传：上一轮 QCA 会话 id（改稿/重开/追加时复用同一 session，保留对话上下文）
        prior_qca_session = None
        for e in reversed(prior_events):
            rid = (e.payload or {}).get("run_id", "") if e.payload else ""
            if isinstance(rid, str) and rid.startswith("sess_"):
                prior_qca_session = rid
                break
        inputs = [e for e in prior_events if e.type == EventType.INPUT_PROVIDED]
        consumed_seq = inputs[-1].seq if inputs else 0   # 本轮消费到的最后一条指令（用于排空执行期追加的指令）
        if had_prior_run and inputs:
            turn_goal = inputs[-1].payload.get("answer") or task.goal
            # QCA 续传不重发 persona/instructions（ADR-080）→ 文件系统纪律打进本轮消息
            arts = [e.payload.get("ref") or e.payload.get("name") or ""
                    for e in prior_events if e.type == EventType.ARTIFACT]
            arts = [a for a in arts if a][-5:]
            agents_excerpt = ""
            if task.project_id and hasattr(self.svc.store, "read_agents"):
                agents_excerpt = self.svc.store.read_agents(task.project_id)
            turn_goal = resume_turn_prefix(
                artifacts=arts,
                is_cloud=True,
                agents_excerpt=agents_excerpt,
            ) + turn_goal
        elif inputs:
            extra = "；".join(i.payload.get("answer", "") for i in inputs if i.payload.get("answer"))
            turn_goal = f"{task.goal}\n\n补充信息：{extra}" if extra else task.goal
        else:
            turn_goal = task.goal
        # 注入人格 + 用户资源（#1 人格 / #2 资源：env/凭证 · mcp · skill）
        env, mcp, skill_refs, skill_inline = {}, [], [], []
        if self.resources is not None:
            pid = task.project_id  # 项目级资源覆盖工作区级（None 时仅工作区级）
            env = self.resources.env_for(task.workspace_id, pid)
            mcp = self.resources.mcp_for(task.workspace_id, pid)
            # 注册技能走 QCA agent.skills；纯文本 playbook 进入人格上下文。
            for s in self._collect_skills(task.workspace_id, pid):
                inline = s.get("instructions") or s.get("prompt") or s.get("content")
                if s.get("skill_id"):
                    skill_refs.append({"type": s.get("qca_type", "custom"), "skill_id": s["skill_id"]})
                elif inline:
                    skill_inline.append((s.get("name", "技能"), str(inline)))
        # 人格：优先用 workspace 定制的Oopz profile（ADR-018），否则默认
        persona = self.persona
        if self.config_service is not None:
            persona = self.config_service.get_assistant(task.workspace_id).system_prompt()
        # 内联技能（playbook）渲染进人格；QCA 注册技能引用走 RunSpec.skills。
        if skill_inline:
            blocks = "\n\n".join(f"## 技能：{n}\n{txt}" for n, txt in skill_inline)
            persona = persona + "\n\n# 可用技能（按需取用）\n" + blocks
        # 注入项目上下文（file-system-base：热区文件 + 先读后写纪律，ADR-122）
        if task.project_id and hasattr(self.svc.store, "read_spec"):
            spec_md = self.svc.store.read_spec(task.project_id)
            journal = self.svc.store.read_journal(task.project_id) if hasattr(self.svc.store, "read_journal") else ""
            memory = self.svc.store.read_memory(task.project_id) if hasattr(self.svc.store, "read_memory") else ""
            agents = self.svc.store.read_agents(task.project_id) if hasattr(self.svc.store, "read_agents") else ""
            index_md = self.svc.store.read_index(task.project_id) if hasattr(self.svc.store, "read_index") else ""
            persona = persona + build_project_context(
                spec_md=spec_md, memory_md=memory, journal_md=journal,
                agents_md=agents, index_md=index_md,
            )
        engine_opts = {}
        # 把项目同步到用户 remote，并把仓库作为 QCA session 资源挂上。
        if task.project_id:
            remote, token = self._resolve_repo(task)
            if not (remote and token) and not had_prior_run:
                # 产物黑洞防护（ADR-115）：未绑仓库的云端首派——沙箱一次性、文件带不回来，
                # 与其静默丢产物，不如友好失败引导绑定（绑定后说「继续」即 reopen 续跑）。
                reason = ("这个项目还没绑定 GitHub 仓库，云端跑出的文件带不回来（沙箱是一次性的）。"
                          "到项目页「绑定 GitHub 仓库」或让 Oopz 自动建一个，然后回来说「继续」即可。")
                self.svc.fail(task_id, reason)
                log.info("run_task task=%s blocked: no repo bound (artifact black hole guard)", task_id)
                return TaskStatus.FAILED.value
            if remote and token:
                ok, sync_msg = self._sync_push(task.project_id, remote, token)
                if not ok:
                    detail = (sync_msg or "Git 同步失败").strip()
                    reason = (f"派活前无法与 GitHub 同步：{detail} "
                                "请到项目页点「同步」处理后再追加指令继续。")
                    self.svc.fail(task_id, reason)
                    log.info("run_task task=%s blocked: sync_push failed (%s)", task_id, sync_msg)
                    return TaskStatus.FAILED.value
                engine_opts["github_repository"] = {"url": remote, "token": token,
                                                    "mount_path": "/workspace/repo"}
                persona = persona + cloud_execution_block()
                # 大文件产物通道（ADR-108）：GitHub 仓库才开（Releases API 需要 owner/repo + token）。
                # 实测约束：QCA 挂载仓库用平台级授权，沙箱 origin URL 不含凭据 → token 必须显式注入 env。
                slug = _repo_slug(remote)
                if slug:
                    env = {**env, "GH_TOKEN": token}
                    persona = persona + _artifact_runbook(slug, task_id)
            else:
                # 续轮但没仓库（历史遗留会话）：文件带不回来——要求把内容直接写进回复。
                # 注意：QCA 续传**不重发 persona**（ADR-080），警示必须并进本轮消息才到得了 agent。
                warn = ("（系统提示：本项目未绑定 Git 仓库，你写的任何文件都带不回来、用户看不到；"
                        "重要产出请直接完整写在回复消息里，长内容分多条。）")
                turn_goal = f"{warn}\n\n{turn_goal}"
                persona = persona + "\n\n# 注意（必读）\n" + warn   # 新建会话的引擎也带上
        spec = RunSpec(goal=turn_goal, instructions=persona, env=env, mcp=mcp, skills=skill_refs,
                       engine_opts=engine_opts)

        marked_running = False
        attempt = 0
        while True:
            try:
                if self._is_interrupted(task_id):            # 打断检查点①：派发/重试前
                    return self._land_interrupted(task_id)
                adapter = self.registry.get(hitl=hitl, qca_model=qca_model)
                if not marked_running:
                    run_id = self._begin_run(adapter, spec, prior_qca_session, had_prior_run)
                    spec.engine_opts["resume"] = True  # 本会话已建，后续重试/续派都 --resume
                    cur = self.svc.store.get_task(task_id)
                    if cur.status == TaskStatus.QUEUED:
                        self.svc.mark_running(task_id, engine=engine_id, run_id=run_id)
                    else:
                        # 续轮（Review/NeedsInput→Running 已切过）：同一连续会话继续，不是重做
                        self.svc.store.append_event(task_id, EventType.RUN_DISPATCHED,
                                                    {"engine": engine_id, "run_id": run_id})
                        self.svc.activity(task_id, "继续执行", process=True)
                    marked_running = True
                else:
                    run_id = adapter.start_run(spec)  # 重试 = 新 Run
                    self.svc.activity(task_id, "正在重新派发执行…", process=True)

                # 连接器/技能没挂上（注入是尽力而为）→ 明确告诉用户，别让人误以为配置已生效
                inj_err = getattr(adapter, "last_inject_error", None)
                if inj_err:
                    self.svc.activity(task_id, "配置的连接器/技能本轮未能挂载到执行环境，"
                                               "任务将以基础能力继续。可稍后到项目页检查连接器/技能配置。",
                                      process=True)
                    log.warning("run_task task=%s resource inject failed: %s", task_id, inj_err)
                with self._act_lock:                 # 登记活跃运行（打断时据此 cancel 云端 turn）
                    self._active[task_id] = (adapter, run_id)
                stream_after = getattr(adapter, "_stream_after", {}).pop(run_id, None)
                final_text = self._drive(task_id, adapter, run_id, stream_after_id=stream_after)
                if self._is_interrupted(task_id):    # 打断检查点②：流收尾后（cancel 让 turn 提前结束）
                    return self._land_interrupted(task_id)
                # 云端引擎：先把 agent push 的产物拉回本地，**再**翻 REVIEW，
                # 保证客户端看到 review 时本地文件已就位（消除竞态）。
                if task.project_id:
                    remote, token = self._resolve_repo(task)
                    if remote and token:
                        self._sync_pull(task.project_id, remote, token)
                        # 沙箱传到 GitHub Releases 的大文件 → 读 manifest 登记成任务产物（ADR-108）
                        try:
                            self._register_release_artifacts(task)
                        except Exception as e:  # noqa: BLE001
                            log.warning("register_release_artifacts FAILED task=%s: %s", task_id, e)
                # 执行期间用户追加的指令 → 本轮结束后接着执行（连续会话，排空队列）
                # **先**检查 followup，**再** to_review——否则 SSE 会在中间 REVIEW 时 stream.end，
                # 客户端断流，续跑第二轮时用户看不到任何进展（bug③）。
                fresh = self.svc.store.get_events(task_id)
                pending = [e for e in fresh
                           if e.type == EventType.INPUT_PROVIDED and e.seq > consumed_seq
                           and e.payload.get("kind") == "followup"]   # 只排空任务对话框追加的指令（非 HITL 答复）
                cur = self.svc.store.get_task(task_id)
                if pending and cur and cur.status not in TERMINAL:
                    if cur.status == TaskStatus.REVIEW:
                        self.svc.continue_for_followup(task_id)   # 已进 REVIEW 才需拉回 RUNNING
                    return self.run_task(task_id, hitl=hitl)
                # 成功收尾（无待排空 followup 时才进 REVIEW）
                self.svc.to_review(task_id)
                log.info("run_task task=%s -> review", task_id)
                self._persist_learning(task, final_text)
                # 最终收尾：把这次任务回写进项目日志（系统保底，保证 log 一定被写）
                self._write_journal(task, fresh, final_text)
                return self.svc.store.get_task(task_id).status.value

            except EngineError as e:
                if self._is_interrupted(task_id):    # 打断检查点③：cancel 可能引发 error/hollow 事件，别当故障重试
                    return self._land_interrupted(task_id)
                attempt += 1
                log.warning("run_task task=%s engine error attempt=%d category=%s: %s",
                            task_id, attempt, e.category, R.sanitize(e.raw))
                if R.is_retryable(e.category) and attempt < self.max_attempts:
                    self.svc.activity(task_id, R.humanize_error(e.category), process=True)
                    self.svc.record_run_event(task_id, "log", "retry", {
                        "attempt": attempt, "category": e.category, "raw": R.sanitize(e.raw),
                    })
                    self.sleep(R.backoff_delay(attempt))
                    continue
                # 不可重试 / 重试耗尽 → Failed（人话原因，不变量 #4）
                reason = self._fail_reason(e)
                self.svc.fail(task_id, reason)
                log.error("run_task task=%s -> FAILED: %s", task_id, reason)
                return self.svc.store.get_task(task_id).status.value

    def _persist_learning(self, task, final_text: str) -> None:
        """Always persist explicit result-contract learnings; ordinary result text is ignored."""
        if not task.project_id or not final_text or not hasattr(self.svc.store, "project_dir"):
            return
        pdir = self.svc.store.project_dir(task.project_id)
        if not pdir:
            return
        try:
            from app.services.learning_proposals import LearningProposalService
            learning = LearningProposalService(pdir)
            rows = learning.generate(text=final_text, task_id=task.id, task_title=task.title,
                                     auto_apply=True)
            if rows and hasattr(self.svc.store, "bump_files_revision"):
                self.svc.store.bump_files_revision(task.project_id, "learning_persist")
            if rows:
                log.info("persisted %d learning item(s) task=%s", len(rows), task.id)
        except Exception as exc:  # learning is additive; never fail an otherwise completed Task
            log.warning("persist learning skipped task=%s: %s", task.id, exc)

    # —— QCA 默认模式：项目 ↔ 用户 GitHub remote 同步（ADR-025）——
    def _resolve_repo(self, task):
        """(remote, token)：token = 项目级覆盖 → workspace 默认。"""
        store = self.svc.store
        if not hasattr(store, "get_project_git"):
            return ("", "")
        g = store.get_project_git(task.project_id) or {}
        remote = g.get("remote", "")
        if self.config_service is not None:
            legacy_pat = g.get("pat", "")
            token = self.config_service.resolve_github_token(
                task.workspace_id, legacy_pat, project_id=task.project_id)
            if legacy_pat and self.config_service.credential_vault_enabled:
                store.set_project_git(task.project_id, pat="")
        else:
            token = g.get("pat", "") or os.environ.get("GITHUB_PAT", "")
        return (remote, token)

    @staticmethod
    def _fail_reason(err: "EngineError") -> str:
        """失败原因人话（P0：hollow_success / corrupt 等给出可操作建议）。"""
        raw = (err.raw or "").lower()
        if "hollow_success" in raw:
            return ("任务看起来结束了，但没有产出可用结果（云端可能暂时不可用）。"
                    "请追加指令重试，或展开文件栏查看仓库是否已有新文件。")
        if "corrupt_output" in raw:
            return "模型回复异常（内容被污染），已自动重试仍失败。请追加指令让任务换个写法继续。"
        if "turn_cancelled" in raw:
            return "云端执行被意外中断，已多次重试仍失败。请追加指令续跑。"
        if R.is_retryable(err.category):
            return "执行后端多次重试仍不可用，已暂时搁置。稍后可追加指令再试。"
        return R.humanize_error(err.category)

    def _record_sync(self, project_id: str, ok: bool, message: str = "") -> None:
        store = self.svc.store
        if hasattr(store, "set_project_sync_meta"):
            store.set_project_sync_meta(project_id, ok=ok, message=message)

    def _sync_push(self, project_id, remote, token) -> tuple:
        """派活前把本地项目同步到 remote。失败返回 (False, 人话原因) 并阻断派发。"""
        try:
            from app.git import sync as _gs
            pdir = self.svc.store.project_dir(project_id)
            if not pdir:
                return True, ""
            sr = _gs.sync_push_detailed(pdir, remote, token, "operra: sync before cloud task")
            if not sr.ok:
                msg = sr.message or "拉取/推送远端失败"
                log.warning("sync_push failed project=%s code=%s: %s", project_id, sr.code, msg)
                self._record_sync(project_id, False, msg)
                return False, msg
            if hasattr(self.svc.store, "bump_files_revision"):
                self.svc.store.bump_files_revision(project_id, "sync_push")
            self._record_sync(project_id, True, "派活前已同步")
            log.info("sync_push ok project=%s", project_id)
            return True, ""
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            try:
                from app.git import sync as _gs
                msg = _gs.humanize_git_error(msg)
            except Exception:  # noqa: BLE001
                pass
            log.warning("sync_push FAILED project=%s remote=%s: %s", project_id, remote, msg)
            self._record_sync(project_id, False, msg)
            return False, msg

    def _sync_pull(self, project_id, remote, token) -> None:
        """任务后把 remote（agent push 的产物）拉回本地。"""
        try:
            from app.git import sync as _gs
            pdir = self.svc.store.project_dir(project_id)
            if not pdir:
                return
            pr = _gs.pull_detailed(pdir, remote, token)
            if pr.ok:
                if hasattr(self.svc.store, "bump_files_revision"):
                    self.svc.store.bump_files_revision(project_id, "sync_pull")
                self._record_sync(project_id, True, "已从远端拉回")
                log.info("sync_pull ok project=%s", project_id)
            else:
                log.warning("sync_pull FAILED project=%s: %s", project_id, pr.message)
                self._record_sync(project_id, False, pr.message)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            try:
                from app.git import sync as _gs
                msg = _gs.humanize_git_error(msg)
            except Exception:  # noqa: BLE001
                pass
            log.warning("sync_pull FAILED project=%s: %s", project_id, msg)
            self._record_sync(project_id, False, msg)

    def _collect_skills(self, workspace_id: str, project_id) -> list:
        """技能收集（ADR-110 file-system-base）：**仓库 skills/ 文件为事实源**，
        SQLite 资源行只当索引/引擎引用缓存。合并规则（后者覆盖同名前者）：
        DB（工作区级+项目级）→ 工作区仓库 skills/ → 项目仓库 skills/。
        agent 直接往项目仓库丢 skills/xx.md 即成为活技能，无需 UI 登记。"""
        merged: dict = {}
        if self.resources is not None:
            for s in self.resources.skill_for(workspace_id, project_id):
                if s.get("name"):
                    merged[s["name"]] = s
        store = self.svc.store
        if hasattr(store, "list_skill_files"):
            layers = []
            if hasattr(store, "get_or_create_workspace"):
                try:
                    layers.append(store.get_or_create_workspace(workspace_id))   # 工作区级（隐藏系统项目）
                except Exception:  # noqa: BLE001
                    pass
            if project_id:
                layers.append(project_id)
            for pid in layers:
                for s in store.list_skill_files(pid):
                    old = merged.get(s["name"], {})
                    # 文件正文为准；引擎引用（skill_id）文件里没有就沿用 DB 缓存的
                    merged[s["name"]] = {**old, **{k: v for k, v in s.items() if v}}
        return list(merged.values())

    def _register_release_artifacts(self, task) -> None:
        """把沙箱上传到 GitHub Releases 的大文件登记成任务产物：读拉回的 artifacts/manifest.json，
        本任务 tag 下未登记过的条目各追加一条 ARTIFACT 事件（幂等，按文件名去重）。ADR-108。"""
        store = self.svc.store
        if not hasattr(store, "project_dir"):
            return
        pdir = store.project_dir(task.project_id)
        if not pdir:
            return
        mf = Path(pdir) / "artifacts" / "manifest.json"
        if not mf.exists():
            return
        try:
            entries = (json.loads(mf.read_text(encoding="utf-8")) or {}).get("artifacts", [])
        except (json.JSONDecodeError, OSError) as e:
            log.warning("manifest.json 不可读 project=%s: %s", task.project_id, e)
            return
        tag = f"artifacts/{task.id}"
        # Release 页面链接（用户从任务页一键跳到 GitHub 下载）；非 GitHub remote 拿不到就留空
        release_url = ""
        try:
            remote = (store.get_project_git(task.project_id) or {}).get("remote", "")
            slug = _repo_slug(remote)
            if slug:
                release_url = f"https://github.com/{slug}/releases/tag/{tag}"
        except Exception:  # noqa: BLE001
            pass
        seen = {e.payload.get("name") for e in store.get_events(task.id)
                if e.type == EventType.ARTIFACT}
        for a in entries:
            name = a.get("name")
            if a.get("release_tag") != tag or not name or name in seen:
                continue
            mb = (a.get("size_bytes") or 0) / 1e6
            store.append_event(task.id, EventType.ARTIFACT, {
                "kind": "release_asset", "name": name, "ref": "artifacts/manifest.json",
                "url": release_url,
                "preview": f"大文件产物（{mb:.1f}MB）已上传 GitHub Release {tag}；指针见 artifacts/manifest.json"})
            log.info("release artifact registered task=%s name=%s", task.id, name)

    def _write_journal(self, task, events, final_text: str) -> None:
        """任务收尾后向项目 JOURNAL.md 追加一条（系统保底，确保 log 被回写）。"""
        if not getattr(task, "project_id", None) or not hasattr(self.svc.store, "append_journal"):
            return
        import datetime as _dt
        ts = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        arts = [e.payload.get("name") or e.payload.get("ref")
                for e in events if e.type == EventType.ARTIFACT]
        arts = [a for a in dict.fromkeys(a for a in arts if a)]
        arts_str = "、".join(arts) or "—"
        summ = " ".join((final_text or "").split())[:160] or "（无摘要）"
        status = self.svc.store.get_task(task.id).status.value
        entry = (f"## {ts} · {task.title}\n"
                 f"- 状态：{status}\n- 产物：{arts_str}\n- 摘要：{summ}\n")
        try:
            self.svc.store.append_journal(task.project_id, entry)
        except Exception:  # noqa: BLE001
            pass
        # AGENTS.md 入口索引的「干到哪」段同步刷新（file-system-base，ADR-108）
        if hasattr(self.svc.store, "update_agents_status"):
            try:
                self.svc.store.update_agents_status(
                    task.project_id,
                    f"最近：{ts} · {task.title} → {status}。摘要：{summ}\n详情见 `JOURNAL.md` 与 `tasks/{task.id}/brief.md`。")
            except Exception:  # noqa: BLE001
                pass
        # 任务人话摘要入库 tasks/<id>/brief.md（摘要进仓库、原始事件留 .operra，ADR-108）
        if hasattr(self.svc.store, "write_task_brief"):
            full = " ".join((final_text or "").split())[:1800] or "（无摘要）"
            brief = (f"# 任务摘要 · {task.title}\n\n"
                     f"- **目标**：{task.goal}\n"
                     f"- **状态**：{status}（{ts}）\n"
                     f"- **产物**：{arts_str}（大文件见 `artifacts/manifest.json`）\n\n"
                     f"## 结果\n{full}\n")
            try:
                self.svc.store.write_task_brief(task.id, brief)
            except Exception:  # noqa: BLE001
                pass

    def _begin_run(self, adapter, spec, prior_qca_session, had_prior_run) -> str:
        """开一段执行。QCA 续轮且有上轮会话 → **复用同一 session 续传**（保留对话上下文）；
        否则新建。续传失败（会话已被回收等）→ 退回新建，靠 SPEC/JOURNAL 重 onboard。"""
        if had_prior_run and prior_qca_session and hasattr(adapter, "resume_run"):
            try:
                return adapter.resume_run(prior_qca_session, spec)
            except Exception:  # noqa: BLE001 — 会话不可用 → 退回新建
                pass
        return adapter.start_run(spec)

    def _drive(self, task_id: str, adapter, run_id: str, stream_after_id: Optional[str] = None) -> str:
        """消费一条 Run 的事件流，翻译成领域事件。返回最终文本。
        若发现可重试故障（error / hollow_success）→ 抛 EngineError 让上层重试。
        """
        sandbox_error_seen = False
        produced_artifact = False
        final_text = ""
        raw_final_text = ""
        saw_done = False

        stream_kw = {}
        if stream_after_id and "after_id" in inspect.signature(adapter.stream_events).parameters:
            stream_kw["after_id"] = stream_after_id
        for ev in adapter.stream_events(run_id, **stream_kw):
            kind = ev.kind
            trace_data = {"run_id": run_id, **(ev.data or {})}
            event_id = trace_data.get("event_id")
            if event_id and hasattr(self.svc.store, "set_run_cursor"):
                self.svc.store.set_run_cursor(task_id, run_id, str(event_id))
            if kind == "status":
                self.svc.record_run_event(task_id, "status", ev.text, trace_data)
                continue
            if kind == "partial":                      # 打字机增量（ADR-114）：只进内存缓冲，不进事件日志
                with self._act_lock:
                    self._partials[task_id] = R.sanitize(ev.text)
                    self._partial_gen[task_id] = self._partial_gen.get(task_id, 0) + 1
                continue
            if kind == "step":
                with self._act_lock:                   # 完整消息落地 → 清增量（前端用 ACTIVITY 替换打字中气泡）
                    self._partials.pop(task_id, None)
                txt = (ev.text or "").strip()
                if txt.lower() in ("turn cancelled", "turn canceled"):   # QCA 平台取消态，不当 bot 回复
                    continue
                if txt and not R.is_corrupt_output(txt):
                    safe = R.sanitize(txt)
                    projected = R.project_deliverable(safe)
                    if projected.cleaned:
                        # 混合消息拆成「过程折叠 + 正式交付」；原文仍完整留在下方 RUN_EVENT Trace。
                        for segment in projected.process_segments:
                            self.svc.activity(task_id, segment, process=True)
                        if projected.text:
                            from app.services.learning_proposals import strip_learning_section
                            visible = strip_learning_section(projected.text)
                            if visible:
                                self.svc.activity(task_id, visible, deliverable=True)
                    else:
                        proc = R.is_process_narration(safe)
                        if proc:
                            self.svc.activity(task_id, safe, process=True, deliverable=False)
                        else:
                            from app.services.learning_proposals import strip_learning_section
                            visible = strip_learning_section(safe)
                            if visible:
                                self.svc.activity(task_id, visible, deliverable=True)
                self.svc.record_run_event(task_id, "step", R.sanitize(ev.text), trace_data)
            elif kind == "log":
                content = str(ev.data.get("content", "")) if ev.data else ""
                if ev.data.get("is_error") or R.looks_like_sandbox_unavailable(content):
                    sandbox_error_seen = True
                self.svc.record_run_event(task_id, "log", "",
                                          {**trace_data, "content": R.sanitize(content)[:200]})
            elif kind == "artifact":
                produced_artifact = True
                self.svc.add_artifact(task_id, kind=ev.data.get("kind", "file"),
                                      ref=ev.data.get("ref", ""), name=ev.data.get("name"))
            elif kind == "action_required":
                # HITL（J2）：登记「需要你」→ 阻塞等用户决策 → 落到引擎 → 续跑同一条流。
                tool_ids = ev.data.get("tool_use_ids") or []
                question = ev.text or "需要你确认这一步"
                q = self._register_pending(task_id)              # 先登记槽位，消除「已 NeedsInput 但无槽位」竞态
                self.svc.request_input(task_id, question, options=ev.data.get("options"))
                decision = self._wait_pending(task_id, q)        # 阻塞（HTTP 线程经 resolve_checkpoint 唤醒）
                self._apply_decision(adapter, run_id, tool_ids, decision)
                self.svc.provide_input(task_id, decision.note)   # NeedsInput→Running
                # 不 return：继续读同一条 SSE，确认后的事件会从这条流到达（docs/05 §3.3）
                continue
            elif kind == "error":
                self.svc.record_run_event(task_id, "error", R.sanitize(ev.text), trace_data)
                cat = R.classify_error(ev.text, ev.data)
                raise EngineError(cat, ev.text)
            elif kind == "done":
                saw_done = True
                raw_final_text = ev.text or ""
                final_text = raw_final_text
                self.svc.record_run_event(task_id, "done", R.sanitize(raw_final_text), trace_data)
                stop = (ev.data or {}).get("stop_reason", "")
                # 平台 cancel（非用户打断）→ 可重试故障，别带着「Turn cancelled」误进 REVIEW
                if stop == "cancel" and not self._is_interrupted(task_id):
                    raise EngineError(R.TRANSIENT_INFRA, "turn_cancelled: QCA turn was cancelled")
                # 确保正式交付进会话（过程 step 可能已写过同文但标了 process）
                projection = R.project_deliverable(final_text)
                if projection.cleaned:
                    final_text = projection.text
                ft = (final_text or "").strip()
                if ft and not R.is_corrupt_output(ft) and not R.is_process_narration(ft):
                    from app.services.learning_proposals import strip_learning_section
                    visible = strip_learning_section(R.sanitize(ft))
                    if visible:
                        self.svc.activity(task_id, visible, deliverable=True)
                break

        if not saw_done:
            raise EngineError(R.TRANSIENT_INFRA, "event stream ended before done")

        # corrupt_output：工具 XML 误入最终答复 → 可重试（别带着残片进 REVIEW）
        if R.is_corrupt_output(raw_final_text):
            raise EngineError(R.TRANSIENT_INFRA, "corrupt_output: assistant message contains tool call markup")

        # hollow_success：end_turn 但其实没干成（沙箱故障期）→ 当作可重试故障
        if R.is_hollow_success(raw_final_text, produced_artifact, sandbox_error_seen):
            raise EngineError(R.TRANSIENT_INFRA, "hollow_success: end_turn 但产物为空且见过沙箱不可用")

        # 把最终答复登记为文本产物（QCA 的 agent_output 暂不可经 API 下载，docs/05 §7）
        if final_text:
            from app.services.learning_proposals import strip_learning_section
            visible_final = strip_learning_section(final_text)
            self.svc.add_artifact(task_id, kind="text", ref="inline",
                                  name="最终答复", preview=visible_final[:500])
        return final_text
