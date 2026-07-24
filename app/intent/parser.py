"""Intent Parser —— NL → 结构化意图（docs/06 §2/§4）。

Walking Skeleton 用**规则版**（确定性、零依赖、可单测），实现最小意图子集：
  task.create / query.list_tasks / query.task_status / review.accept
接口 `IntentParser.parse()` 保持独立，便于以后接入云端语义解析器
只需实现同一接口，上层 Operator 无感（docs/06：解析与消解分离）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


# 最小意图子集的 action 常量（与 docs/06 §4 对齐）
TASK_CREATE = "task.create"
QUERY_LIST = "query.list_tasks"
QUERY_STATUS = "query.task_status"
REVIEW_ACCEPT = "review.accept"
REVIEW_REVISE = "review.revise"             # docs/06 §C
REVIEW_DISCARD = "review.discard"
CHECKPOINT_APPROVE = "checkpoint.approve"   # docs/06 §B
CHECKPOINT_DENY = "checkpoint.deny"
CHECKPOINT_ANSWER = "checkpoint.answer"
TASK_SET_PRIORITY = "task.set_priority"     # docs/06 §A
SUMMARY_GENERATE = "summary.generate"       # docs/06 §D
CONFIG_SET_ASSISTANT = "config.set_assistant"  # docs/06 §E（LUI：Oopz 改自己名字/风格，ADR-018）
PROJECT_CREATE = "project.create"           # 新建项目（ADR-017）
TASK_ASSIGN_PROJECT = "task.assign_project" # 把已有任务归到项目
META_HELP = "meta.help"
META_CHAT = "meta.chat"   # 闲聊/打招呼/问身份/道谢——不该变成任务

# 所有 Operator 当前能处理的 action（供 LLM 解析约束输出范围）
KNOWN_ACTIONS = {
    TASK_CREATE, QUERY_LIST, QUERY_STATUS, REVIEW_ACCEPT, REVIEW_REVISE, REVIEW_DISCARD,
    CHECKPOINT_APPROVE, CHECKPOINT_DENY, TASK_SET_PRIORITY, SUMMARY_GENERATE,
    CONFIG_SET_ASSISTANT, PROJECT_CREATE, TASK_ASSIGN_PROJECT, META_HELP, META_CHAT,
}


@dataclass
class Intent:
    action: str
    slots: Dict[str, Any] = field(default_factory=dict)
    target_ref: Optional[str] = None   # 指代原文（"那个落地页"），由 Operator 消解成 id
    confidence: float = 1.0
    source: str = "operator_chat"


class IntentParser:
    """基类接口。"""
    def parse(self, text: str, source: str = "operator_chat") -> Intent:
        raise NotImplementedError


# —— 规则触发词 ——
_LIST_PAT = re.compile(r"(都有什么|有啥|在进行|进行中|任务列表|看板|现在.*任务|所有任务|需要我|待办)")
_HELP_PAT = re.compile(r"(帮我做什么|怎么用|使用说明|help)")
# 闲聊/打招呼/问身份/道谢——不该变成任务（browser E2E 发现的真实糟糕体验）
_GREET_PAT = re.compile(r"^(你好|您好|嗨+|hi|hello|哈喽|喂|在吗|在么|在不在|早上好|晚上好|下午好|早|哈喽)", re.I)
_IDENTITY_PAT = re.compile(r"(你是谁|你叫什么|你的?名字|你是什么|你能干(什么|嘛|啥|什么)|你能做(什么|啥)|你会(什么|啥)|自我介绍|介绍一下你|你能帮.{0,3}什么)")
_THANKS_PAT = re.compile(r"(谢谢|谢了|感谢|多谢|thx|thanks|辛苦了|干得好|做得好|你真棒|赞)", re.I)
# 新建项目（ADR-017）
_PROJECT_PAT = re.compile(r"(?:新建|建个|建一个|开个|开一个|立个|起个|新)\s*项目\s*[叫名为是:：]*\s*[「\"']?([^\s「」\"'，。,.]{0,16})")
# 把已有任务归到某项目："把『落地页』放到咖啡电商项目"
_ASSIGN_PROJECT = re.compile(r"(?:把|将)\s*[「\"']?([^「」\"'，。]{1,30}?)[」\"']?\s*(?:放到|移到|归到|挂到|归入|加到|放进|移进|加入|放在)\s*[「\"']?([^\s「」\"'，。]{1,16})\s*项目")
# 在某项目下派任务："在咖啡电商项目下做X" / "给咖啡电商项目加个任务：X"
_CREATE_IN_PROJECT = re.compile(r"^(?:在|给|为)\s*([^\s「」，。]{1,16})\s*项目(?:下|里|中)?\s*(?:加(?:个|一个)?任务)?[:：]?\s*(.+)$")
_ACCEPT_PAT = re.compile(r"(验收|接受|就它了|采纳|这版可以|没问题.*用)")
_STATUS_PAT = re.compile(r"(卡在哪|进度|状态|到哪了|怎么样了|做到哪)")
_PRIORITY_PAT = re.compile(r"(最优先|优先做|提高优先级|置顶|先做|最重要|降低优先级|往后排|不急)")
_PRIORITY_HIGH = re.compile(r"(最优先|优先做|提高优先级|置顶|先做|最重要|加急)")
_SUMMARY_PAT = re.compile(r"(周报|日报|总结|汇总|报告.*完成|完成了什么|做了什么)")
# 配置Oopz 自己（LUI，ADR-018）
_RENAME_PAT = re.compile(r"(?:改名叫|以后叫你|叫你|名字改成|名字叫|助手叫|你就叫)\s*[「\"']?([^\s「」\"'，。,.]{1,12})")
# 只认明确指向「Oopz 怎么说话」的复合词，避免误伤如「参考 Apple 风格」
_STYLE_TRIGGER = re.compile(r"(说话风格|沟通风格|语言风格|说话方式|语气|口吻|你说话)")
_STYLE_DESC = re.compile(r"(?:说话风格|沟通风格|语言风格|说话方式|语气|口吻|你说话)\s*(?:要|得|变得|改得|换成|更|再)?\s*([一-龥]{2,6}?)(?:一点|点儿|点|些|吧|啊|。|，|$)")
# 卡点回应（HITL，docs/06 §B）
_REVISE_PAT = re.compile(r"(改一下|改短|改长|改成|修改|再改|调整一下|重做|再来一版|换一版|这版不行|不满意|优化一下)")
_DISCARD_PAT = re.compile(r"(放弃|不要了|丢弃|废弃|别做了|不做了|这个不要|删掉这个)")
_DENY_PAT = re.compile(r"(拒绝|否决|别发|先别|不要发|驳回|停一下)")  # 不含「不行/不可以」(与 review.revise 歧义)
_APPROVE_EXPLICIT = re.compile(r"(批准|放行|发吧|去吧|可以发|确认无误|同意执行|准许|继续吧)")
_AFFIRM_SHORT = re.compile(r"(可以|可以了|好|好的|行|ok|通过|没问题|对|嗯|是的|同意|确认)", re.I)
# 指代某个任务：引号内、或「那个X」
_REF_QUOTED = re.compile(r"[“「『\"']([^”」』\"']{1,40})[”」』\"']")
_REF_THAT = re.compile(r"那个([一-龥A-Za-z0-9]{1,20})")


# 「那个X」里 X 后面常跟的查询尾词，需剥掉（"那个落地页进度如何" → "落地页"）
_REF_SUFFIXES = ("进度如何", "进度", "状态", "卡在哪了", "卡在哪", "怎么样了", "怎么样",
                 "到哪了", "做到哪了", "做到哪", "如何", "的进展", "进展")


def _clean_ref(ref: str) -> str:
    ref = ref.strip()
    changed = True
    while changed:
        changed = False
        for suf in _REF_SUFFIXES:
            if ref.endswith(suf) and len(ref) > len(suf):
                ref = ref[: -len(suf)]
                changed = True
    return ref


def _extract_ref(text: str) -> Optional[str]:
    m = _REF_QUOTED.search(text)
    if m:
        return m.group(1).strip()
    m = _REF_THAT.search(text)
    if m:
        return _clean_ref(m.group(1))
    return None


class RuleBasedIntentParser(IntentParser):
    """关键词/启发式规则解析（happy path 足够；歧义低置信交 Operator 反问）。"""

    def parse(self, text: str, source: str = "operator_chat") -> Intent:
        t = (text or "").strip()
        if not t:
            return Intent(META_HELP, confidence=0.3, source=source)

        if _HELP_PAT.search(t):
            return Intent(META_HELP, source=source)

        # 闲聊/身份/道谢 —— 绝不变成任务
        if _IDENTITY_PAT.search(t):
            return Intent(META_CHAT, slots={"kind": "identity"}, source=source)
        if _THANKS_PAT.search(t):
            return Intent(META_CHAT, slots={"kind": "thanks"}, source=source)
        if _GREET_PAT.match(t) and len(t) <= 8:
            return Intent(META_CHAT, slots={"kind": "greeting"}, source=source)

        # 卡点否决（HITL）：明确拒绝词
        if _DENY_PAT.search(t):
            return Intent(CHECKPOINT_DENY, slots={"text": t}, target_ref=_extract_ref(t),
                          confidence=0.85, source=source)

        # 卡点批准 / 软肯定（HITL）：显式放行词，或整句就是一个短肯定。
        # 注意：approve 与 review.accept 都可能是「可以」——这里只产出 approve 信号，
        # 由 Operator 据上下文消解（有 NeedsInput 任务→批准；有 Review 任务→验收，docs/06 §5）。
        if _APPROVE_EXPLICIT.search(t) or (len(t) <= 6 and _AFFIRM_SHORT.fullmatch(t)):
            return Intent(CHECKPOINT_APPROVE, target_ref=_extract_ref(t),
                          confidence=0.75, source=source)

        # 放弃产物（不可逆，Operator 会先确认）
        if _DISCARD_PAT.search(t):
            return Intent(REVIEW_DISCARD, target_ref=_extract_ref(t), confidence=0.8, source=source)

        # 要求修改（带反馈）
        if _REVISE_PAT.search(t):
            return Intent(REVIEW_REVISE, slots={"feedback": t}, target_ref=_extract_ref(t),
                          confidence=0.75, source=source)

        # 验收类（显式「验收/接受」）：需要指代某个任务（或上下文里的当前任务）
        if _ACCEPT_PAT.search(t):
            return Intent(REVIEW_ACCEPT, target_ref=_extract_ref(t),
                          confidence=0.8, source=source)

        # 查询某任务状态：有「进度/卡在哪」且有指代
        if _STATUS_PAT.search(t):
            ref = _extract_ref(t)
            if ref:
                return Intent(QUERY_STATUS, target_ref=ref, confidence=0.8, source=source)
            return Intent(QUERY_LIST, confidence=0.6, source=source)

        # 把已有任务归到项目（先于「新建项目」判，避免误吞）
        ma = _ASSIGN_PROJECT.search(t)
        if ma:
            return Intent(TASK_ASSIGN_PROJECT, slots={"project_ref": ma.group(2).strip()},
                          target_ref=ma.group(1).strip(), confidence=0.8, source=source)
        # 在某项目下派任务
        mc = _CREATE_IN_PROJECT.match(t)
        if mc and "项目" in t:
            return Intent(TASK_CREATE, slots={"goal": mc.group(2).strip(), "project_ref": mc.group(1).strip()},
                          confidence=0.8, source=source)
        # 新建项目
        mp = _PROJECT_PAT.search(t)
        if mp:
            return Intent(PROJECT_CREATE, slots={"name": mp.group(1).strip()}, confidence=0.8, source=source)

        # 配置Oopz 自己（改名 / 改风格）——一号管理员 LUI
        m = _RENAME_PAT.search(t)
        if m:
            return Intent(CONFIG_SET_ASSISTANT, slots={"name": m.group(1)}, confidence=0.85, source=source)
        if _STYLE_TRIGGER.search(t):
            md = _STYLE_DESC.search(t)
            style = md.group(1) if md else t
            return Intent(CONFIG_SET_ASSISTANT, slots={"style": style}, confidence=0.7, source=source)

        # 总结/周报
        if _SUMMARY_PAT.search(t):
            return Intent(SUMMARY_GENERATE, source=source)

        # 改优先级
        if _PRIORITY_PAT.search(t):
            pri = "high" if _PRIORITY_HIGH.search(t) else "low"
            return Intent(TASK_SET_PRIORITY, slots={"priority": pri},
                          target_ref=_extract_ref(t), confidence=0.7, source=source)

        # 列表/总览类
        if _LIST_PAT.search(t):
            return Intent(QUERY_LIST, source=source)

        # 兜底：当作派任务（task.create），原文即 goal
        return Intent(TASK_CREATE, slots={"goal": t}, confidence=0.7, source=source)
