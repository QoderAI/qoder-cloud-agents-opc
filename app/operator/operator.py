"""Operator（运营官）—— 对话式控制面的编排器（docs/06 §2）。

把 Intent Parser 的意图**消解引用 + 确认闸门(最小) + 调协调层动作 + 出人话回复**。
Walking Skeleton 范围：最小意图子集 + happy path（不做多轮澄清/复杂确认）。
task.create 会在后台线程派发执行（Dispatcher 阻塞，不能卡住对话）。
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.domain.events import EventType
from app.domain.task import Task, TaskStatus, VisibleBucket, bucket_of, title_from_goal
from app.intent.parser import (
    IntentParser, RuleBasedIntentParser, Intent,
    TASK_CREATE, QUERY_LIST, QUERY_STATUS, REVIEW_ACCEPT, REVIEW_REVISE, REVIEW_DISCARD,
    CHECKPOINT_APPROVE, CHECKPOINT_DENY, TASK_SET_PRIORITY, SUMMARY_GENERATE,
    CONFIG_SET_ASSISTANT, PROJECT_CREATE, TASK_ASSIGN_PROJECT, META_HELP, META_CHAT,
)
from app.services.task_service import TaskService
from app.services.triage import Triage, RuleBasedTriage
from app.dispatch.dispatcher import Dispatcher, Decision


_BUCKET_LABEL = {   # 纯文本状态名（不用 emoji 当状态，见 UI 一致性约定）
    VisibleBucket.RUNNING: "进行中",
    VisibleBucket.ACTION_REQUIRED: "需要你",
    VisibleBucket.READY: "有结果",     # ADR-079：有结果即完成，不再叫「待验收」
    VisibleBucket.DONE: "已完成",
    VisibleBucket.ERROR: "出错",
}


@dataclass
class OperatorReply:
    reply: str
    action: str
    task_id: Optional[str] = None
    data: Optional[Dict[str, Any]] = None


class Operator:
    def __init__(self, task_service: TaskService, dispatcher: Dispatcher,
                 parser: Optional[IntentParser] = None,
                 triage: Optional[Triage] = None,
                 config_service=None, project_service=None,
                 plan_preview=None):
        self.svc = task_service
        self.store = task_service.store
        self.dispatcher = dispatcher
        self.parser = parser or RuleBasedIntentParser()
        self.triage = triage or RuleBasedTriage()
        self.config = config_service       # Oopz 一号管理员配置中枢（ADR-018）
        self.projects = project_service    # 项目服务（ADR-017）
        self._plan = plan_preview          # 计划预览（调研 #3）；None → 规则版
        # 确认闸门（docs/06 §6）：不可逆动作先确认。workspace → {"kind","task_id","title"}
        self._pending_confirm: Dict[str, dict] = {}
        # 任务提案（对话形态：先弹卡片确认，再新建）。workspace → {"goal","project_ref"}
        self._pending_proposal: Dict[str, dict] = {}

    # —— 主入口：一条用户消息 → 一次回复 ——
    def handle(self, workspace_id: str, text: str, source: str = "operator_chat") -> OperatorReply:
        intent = self.parser.parse(text, source=source)

        # —— 任务提案的确认（对话形态核心：先确认再新建）——
        proposal = self._pending_proposal.get(workspace_id)
        if proposal is not None:
            if intent.action == CHECKPOINT_APPROVE:
                self._pending_proposal.pop(workspace_id, None)
                return self._do_create(workspace_id, proposal["goal"], proposal.get("project_ref"))
            if intent.action == CHECKPOINT_DENY:
                self._pending_proposal.pop(workspace_id, None)
                return OperatorReply(f"好，先不派「{title_from_goal(proposal['goal'])}」。需要时再说。",
                                     "task.propose_cancelled")
            if intent.action == TASK_CREATE:   # 用户改了描述 → 用新的重新提案
                self._pending_proposal.pop(workspace_id, None)
                return self._propose(workspace_id, intent)
            self._pending_proposal.pop(workspace_id, None)  # 其它意图 → 放弃提案，正常处理这条

        # —— 确认闸门（docs/06 §6）：有待确认的不可逆动作，先消化它 ——
        confirm = self._pending_confirm.get(workspace_id)
        if confirm is not None:
            self._pending_confirm.pop(workspace_id, None)
            if intent.action == CHECKPOINT_APPROVE:
                return self._exec_confirmed(workspace_id, confirm)
            if intent.action == CHECKPOINT_DENY:
                return OperatorReply(f"好，保留「{confirm['title']}」，不动它。", "meta.cancel_confirm")
            # 其它意图 → 视为放弃确认，继续正常处理这条新消息

        pending = self._pending_task(workspace_id)   # 正等你回应的卡点任务（HITL）

        # —— 卡点回应（HITL，docs/06 §B / §5 上下文消解）——
        if intent.action == CHECKPOINT_DENY:
            return self._resolve_cp(workspace_id, intent, Decision.deny(intent.slots.get("text", "")), pending)
        if intent.action == CHECKPOINT_APPROVE:
            if pending:
                return self._resolve_cp(workspace_id, intent, Decision.approve(), pending)
            return self._accept(workspace_id, intent)        # 无待确认 → 软肯定当作验收
        # 上下文延续：正等你回应卡点时，自由文本当作澄清回答（checkpoint.answer）
        if intent.action == TASK_CREATE and pending:
            return self._resolve_cp(workspace_id, intent, Decision.answer(text), pending)
        # 上下文延续：有任务正等澄清（Triage 判定信息不足）→ 这句当作补充信息
        clar = self._clarifying_task(workspace_id)
        if intent.action == TASK_CREATE and clar:
            self.svc.provide_clarification(clar.id, text)   # Clarifying→Queued
            self._dispatch_async(clar.id)
            return OperatorReply(f"信息够了，开始做「{clar.title}」。", TASK_CREATE, task_id=clar.id)

        if intent.action == TASK_CREATE:
            return self._propose(workspace_id, intent)   # 对话形态：先提案卡片，确认后才建
        if intent.action == QUERY_LIST:
            return self._list(workspace_id)
        if intent.action == QUERY_STATUS:
            return self._status(workspace_id, intent)
        if intent.action == TASK_SET_PRIORITY:
            return self._set_priority(workspace_id, intent)
        if intent.action == SUMMARY_GENERATE:
            return self._summary(workspace_id)
        if intent.action == CONFIG_SET_ASSISTANT:
            return self._set_assistant(workspace_id, intent)
        if intent.action == META_CHAT:
            return self._chat(workspace_id, intent)
        if intent.action == PROJECT_CREATE:
            return self._create_project(workspace_id, intent)
        if intent.action == TASK_ASSIGN_PROJECT:
            return self._assign_project(workspace_id, intent)
        if intent.action == REVIEW_ACCEPT:
            # 没有待验收但有待确认 → 当作批准（graceful）
            if pending and not self._tasks_in(workspace_id, VisibleBucket.READY):
                return self._resolve_cp(workspace_id, intent, Decision.approve(), pending)
            return self._accept(workspace_id, intent)
        if intent.action == REVIEW_REVISE:
            return self._revise(workspace_id, intent)
        if intent.action == REVIEW_DISCARD:
            return self._discard(workspace_id, intent)
        return self._help()

    # —— Review 改/弃（J3，docs/06 §C）——
    def _revise(self, workspace_id: str, intent: Intent) -> OperatorReply:
        task = self._resolve(workspace_id, intent.target_ref, prefer=VisibleBucket.READY)
        if task is None:
            return OperatorReply("要修改哪个产物？", REVIEW_REVISE)
        if bucket_of(task.status) != VisibleBucket.READY:
            return OperatorReply(f"「{task.title}」还没到待验收。", REVIEW_REVISE, task_id=task.id)
        self.svc.revise(task.id, intent.slots.get("feedback", ""))   # Review→Running
        self._dispatch_async(task.id)
        return OperatorReply(f"收到，按你的反馈重做「{task.title}」。", REVIEW_REVISE, task_id=task.id)

    def _discard(self, workspace_id: str, intent: Intent) -> OperatorReply:
        task = self._resolve(workspace_id, intent.target_ref, prefer=VisibleBucket.READY)
        if task is None:
            return OperatorReply("要放弃哪个任务？", REVIEW_DISCARD)
        # 不可逆 → 先确认（docs/06 §6）
        self._pending_confirm[workspace_id] = {"kind": "discard", "task_id": task.id, "title": task.title}
        return OperatorReply(f"确定要放弃「{task.title}」吗？这步不可撤销。回复『确认』执行，或『不』保留。",
                             REVIEW_DISCARD, task_id=task.id)

    def _exec_confirmed(self, workspace_id: str, confirm: dict) -> OperatorReply:
        if confirm["kind"] == "discard":
            self.svc.cancel(confirm["task_id"])
            return OperatorReply(f"已放弃「{confirm['title']}」。", REVIEW_DISCARD, task_id=confirm["task_id"])
        return self._help()

    # —— HITL 卡点消解 ——
    def _resolve_cp(self, workspace_id: str, intent: Intent, decision: Decision,
                    pending: Optional[Task]) -> OperatorReply:
        task = pending
        if task is None and intent.target_ref:
            task = self._resolve(workspace_id, intent.target_ref, prefer=VisibleBucket.ACTION_REQUIRED)
        if task is None:
            return OperatorReply("现在没有需要你确认的任务。", intent.action)
        ok = self.dispatcher.resolve_checkpoint(task.id, decision)
        if not ok:
            return OperatorReply(f"「{task.title}」现在不在等待确认。", intent.action, task_id=task.id)
        verb = {"approve": "已批准，继续执行", "deny": "已否决", "answer": "已收到你的回应，继续执行"}[decision.kind]
        return OperatorReply(f"{verb}：「{task.title}」", intent.action, task_id=task.id)

    def _pending_task(self, workspace_id: str) -> Optional[Task]:
        """正卡在 NeedsInput 且 dispatch 线程在等决策的任务（取最近）。"""
        cands = [t for t in self.store.list_tasks(workspace_id)
                 if t.status == TaskStatus.NEEDS_INPUT and self.dispatcher.has_pending(t.id)]
        return cands[0] if cands else None

    def _tasks_in(self, workspace_id: str, bucket: VisibleBucket):
        return [t for t in self.store.list_tasks(workspace_id) if bucket_of(t.status) == bucket]

    # —— 各意图 ——
    def _propose(self, workspace_id: str, intent: Intent) -> OperatorReply:
        """对话形态：不直接建任务，先给一张可确认的任务卡片（用户确认后才新建）。"""
        goal = intent.slots.get("goal", "").strip()
        if not goal:
            return self._help()
        ref = intent.slots.get("project_ref")
        from app.operator.plan import PlanPreview
        preview = self._plan or PlanPreview()
        plan_steps = preview.steps(goal)
        self._pending_proposal[workspace_id] = {"goal": goal, "project_ref": ref, "plan": plan_steps}
        plan_txt = "\n".join(f"· {s}" for s in plan_steps)
        return OperatorReply(
            reply=f"听起来你想做这件事。我整理成任务并拟了执行计划，你确认后我再派出去——\n{plan_txt}",
            action="task.propose",
            data={"propose": {"title": title_from_goal(goal), "goal": goal, "project": ref,
                              "plan": plan_steps}},
        )

    def _do_create(self, workspace_id: str, goal: str, ref: Optional[str] = None) -> OperatorReply:
        """真正创建+派发（用户已确认提案后调用）。"""
        # 任务必属一个项目（ADR-019）：指定了就挂上去（找不到顺手建），没指定用「收件箱」
        project_id, project_note = None, ""
        if self.projects:
            proj = self._resolve_or_create_project(workspace_id, ref) if ref \
                else self.projects.default_project(workspace_id)
            project_id = proj.id
            project_note = f"（项目：{proj.name}）"
        task = self.svc.create_task(workspace_id, goal, project_id=project_id)
        # Triage：信息是否充足（J1）
        verdict = self.triage.assess(goal)
        if not verdict.sufficient:
            self.svc.submit(task.id, sufficient=False)     # Triage→Clarifying
            q = "　".join(verdict.questions)
            self.svc.request_clarification(task.id, q)
            return OperatorReply(
                reply=f"想先跟你确认几点，好把「{task.title}」{project_note}做对：\n{chr(10).join('· ' + x for x in verdict.questions)}",
                action=TASK_CREATE, task_id=task.id,
            )
        self.svc.submit(task.id)                            # Triage→Queued
        self._dispatch_async(task.id)
        return OperatorReply(
            reply=f"已派出任务「{task.title}」{project_note}，正在安排执行。有结果后，卡片上会亮个小红点提示你。",
            action=TASK_CREATE, task_id=task.id,
        )

    # —— 项目解析/关联（ADR-017）——
    def _resolve_project(self, workspace_id: str, ref: Optional[str]):
        if not ref or not self.projects:
            return None
        r = ref.lower()
        projs = self.projects.store.list_projects(workspace_id)
        hits = [p for p in projs if r in p.name.lower() or p.name.lower() in r]
        return hits[0] if hits else None

    def _resolve_or_create_project(self, workspace_id: str, ref: str):
        p = self._resolve_project(workspace_id, ref)
        return p or self.projects.create_project(workspace_id, ref)

    def _assign_project(self, workspace_id: str, intent: Intent) -> OperatorReply:
        """把已有任务归到某项目。"""
        if self.projects is None:
            return OperatorReply("（项目服务未接入）", TASK_ASSIGN_PROJECT)
        task = self._resolve(workspace_id, intent.target_ref)
        if task is None:
            return OperatorReply(f"没找到「{intent.target_ref or ''}」这个任务。", TASK_ASSIGN_PROJECT)
        proj = self._resolve_or_create_project(workspace_id, intent.slots.get("project_ref", ""))
        try:
            self.store.set_task_project(task.id, proj.id)
        except (NotImplementedError, ValueError):
            # File-System-Base 中项目就是仓库；已执行任务的成果、历史和 git 边界
            # 不能靠改一个 project_id 安全迁走。明确拒绝，避免生产路径抛 500。
            return OperatorReply(
                f"不能把已有任务「{task.title}」直接移到另一个项目。项目对应独立仓库，"
                f"强行移动会让任务历史与成果文件分离。请在「{proj.name}」新建任务，并在目标里引用旧成果。",
                TASK_ASSIGN_PROJECT, task_id=task.id,
                data={"project_id": task.project_id, "unsupported": True},
            )
        return OperatorReply(f"已把「{task.title}」归到项目「{proj.name}」，我会在项目状态里盯着它。",
                             TASK_ASSIGN_PROJECT, task_id=task.id, data={"project_id": proj.id})

    def _clarifying_task(self, workspace_id: str) -> Optional[Task]:
        cands = [t for t in self.store.list_tasks(workspace_id)
                 if t.status == TaskStatus.CLARIFYING]
        return cands[0] if cands else None

    def _list(self, workspace_id: str) -> OperatorReply:
        tasks = self.store.list_tasks(workspace_id)
        if not tasks:
            return OperatorReply("现在还没有任务。你可以直接说要做什么，我来派出去。", QUERY_LIST)
        groups: Dict[VisibleBucket, List[Task]] = {}
        for t in tasks:
            groups.setdefault(bucket_of(t.status), []).append(t)
        lines = []
        for bucket in (VisibleBucket.ACTION_REQUIRED, VisibleBucket.READY,
                       VisibleBucket.RUNNING, VisibleBucket.ERROR, VisibleBucket.DONE):
            items = groups.get(bucket)
            if not items:
                continue
            lines.append(f"{_BUCKET_LABEL[bucket]}（{len(items)}）：")
            for t in items:
                lines.append(f"  · {t.title}")
        return OperatorReply("\n".join(lines), QUERY_LIST,
                             data={"count": len(tasks)})

    def _status(self, workspace_id: str, intent: Intent) -> OperatorReply:
        task = self._resolve(workspace_id, intent.target_ref)
        if task is None:
            return self._not_found(intent.target_ref, workspace_id)
        acts = [e.payload["text"] for e in self.store.get_events(task.id)
                if e.type == EventType.ACTIVITY]
        latest = acts[-1] if acts else "（暂无进展）"
        bucket = _BUCKET_LABEL.get(bucket_of(task.status), task.status.value)
        return OperatorReply(
            reply=f"「{task.title}」当前 {bucket}。最近进展：{latest}",
            action=QUERY_STATUS, task_id=task.id,
        )

    def _accept(self, workspace_id: str, intent: Intent) -> OperatorReply:
        task = self._resolve(workspace_id, intent.target_ref, prefer=VisibleBucket.READY)
        if task is None:
            return OperatorReply("没找到待验收的任务。你要验收哪个？", REVIEW_ACCEPT)
        if bucket_of(task.status) != VisibleBucket.READY:
            return OperatorReply(f"「{task.title}」还没到待验收（当前 {task.status.value}）。", REVIEW_ACCEPT,
                                 task_id=task.id)
        self.svc.accept(task.id)
        return OperatorReply(f"已验收「{task.title}」，标记为完成。", REVIEW_ACCEPT, task_id=task.id)

    def _set_priority(self, workspace_id: str, intent: Intent) -> OperatorReply:
        task = self._resolve(workspace_id, intent.target_ref)
        if task is None:
            return OperatorReply("要调整哪个任务的优先级？", TASK_SET_PRIORITY)
        pri = intent.slots.get("priority", "high")
        self.svc.set_priority(task.id, pri)
        label = {"high": "最优先", "low": "往后排", "normal": "普通"}.get(pri, pri)
        return OperatorReply(f"好的，「{task.title}」已设为{label}。", TASK_SET_PRIORITY, task_id=task.id)

    def _summary(self, workspace_id: str) -> OperatorReply:
        tasks = self.store.list_tasks(workspace_id)
        if not tasks:
            return OperatorReply("这段时间还没有任务。", SUMMARY_GENERATE)
        counts: Dict[VisibleBucket, int] = {}
        for t in tasks:
            counts[bucket_of(t.status)] = counts.get(bucket_of(t.status), 0) + 1
        done = [t.title for t in tasks if bucket_of(t.status) == VisibleBucket.DONE]
        parts = [f"共 {len(tasks)} 个任务。"]
        seg = "、".join(f"{_BUCKET_LABEL.get(b, b.value)} {n}" for b, n in counts.items())
        parts.append(seg)
        if done:
            parts.append("已完成：" + "、".join(done[:8]))
        return OperatorReply("　".join(parts), SUMMARY_GENERATE, data={"count": len(tasks)})

    def _set_assistant(self, workspace_id: str, intent: Intent) -> OperatorReply:
        """LUI：Oopz 改自己的名字/风格（一号管理员，ADR-018）。"""
        if self.config is None:
            return OperatorReply("（配置服务未接入）", CONFIG_SET_ASSISTANT)
        name = intent.slots.get("name")
        style = intent.slots.get("style")
        p = self.config.set_assistant(workspace_id, name=name, style=style)
        if name:
            return OperatorReply(f"好的，以后我就叫「{p.name}」。", CONFIG_SET_ASSISTANT)
        return OperatorReply(f"好的，我会用更{p.style}的方式跟你说话。", CONFIG_SET_ASSISTANT)

    def _create_project(self, workspace_id: str, intent: Intent) -> OperatorReply:
        if self.projects is None:
            return OperatorReply("（项目服务未接入）", PROJECT_CREATE)
        name = (intent.slots.get("name") or "").strip()
        if not name:
            return OperatorReply("这个项目叫什么名字？", PROJECT_CREATE)
        p = self.projects.create_project(workspace_id, name)
        return OperatorReply(f"已建好项目「{p.name}」。之后派的活可以挂到它下面，我会持续盯它的状态。",
                             PROJECT_CREATE, data={"project_id": p.id})

    def _name(self, workspace_id: str) -> str:
        return self.config.get_assistant(workspace_id).name if self.config else "Oopz"

    def _chat(self, workspace_id: str, intent: Intent) -> OperatorReply:
        """闲聊/身份/道谢——用人话回应，不建任务。"""
        name = self._name(workspace_id)
        kind = intent.slots.get("kind")
        if kind == "identity":
            return OperatorReply(
                f"我是「{name}」，帮你把活儿张罗明白——派活、盯项目、配工具、收口，"
                "对我说一句话就行。", META_CHAT)
        if kind == "thanks":
            return OperatorReply("不客气，随时叫我。", META_CHAT)
        return OperatorReply(f"嗨，我是{name}。有什么要安排的，直接说就行。", META_CHAT)

    def _help(self) -> OperatorReply:
        name = self._name("")  # help 无 ws 上下文时用默认名
        return OperatorReply(
            f"我是{name}，帮你把活儿张罗明白。直接对我说要做什么，我就派出去；也可以问「现在都有什么在进行」、"
            "「那个X 进度如何」、给任务追加指令、或「以后叫你 XX」。你只管说，执行我来安排。",
            META_HELP,
        )

    # —— 引用消解（docs/06 §5 的最小版：标题/目标子串匹配）——
    def _resolve(self, workspace_id: str, ref: Optional[str],
                 prefer: Optional[VisibleBucket] = None) -> Optional[Task]:
        tasks = self.store.list_tasks(workspace_id)
        if ref:
            r = ref.lower()
            hits = [t for t in tasks if r in t.title.lower() or r in t.goal.lower()]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1 and prefer:
                pref = [t for t in hits if bucket_of(t.status) == prefer]
                if len(pref) == 1:
                    return pref[0]
            return hits[0] if hits else None
        # 无指代：若指定了偏好桶且唯一 → 取它（如待验收只有一个）
        if prefer:
            pref = [t for t in tasks if bucket_of(t.status) == prefer]
            if len(pref) == 1:
                return pref[0]
        return None

    def _not_found(self, ref: Optional[str], workspace_id: str) -> OperatorReply:
        names = [t.title for t in self.store.list_tasks(workspace_id)][:5]
        hint = ("当前任务：" + "、".join(names)) if names else "现在还没有任务。"
        return OperatorReply(f"没找到你说的「{ref or ''}」。{hint}", QUERY_STATUS)

    # —— 后台派发 ——
    def _dispatch_async(self, task_id: str) -> None:
        def _run():
            try:
                self.dispatcher.run_task(task_id)
            except Exception as e:  # noqa: BLE001  —— 兜底：派发线程不该把异常吞掉无痕
                self.svc.fail(task_id, f"派发执行时出错：{type(e).__name__}")
        threading.Thread(target=_run, daemon=True).start()
