"""Dispatcher 弹性原语：错误分类 / hollow_success 检测 / 退避 / 人话脱敏。

落地 ADR-012 / docs/05 §8 的基础部分（Walking Skeleton 版）。
纯函数 + 标准库，可单测。
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import Optional


# —— 错误类别（docs/05 §8.1）——
TRANSIENT_INFRA = "transient_infra"
RATE_LIMITED = "rate_limited"
NETWORK = "network"
AUTH = "auth"
BAD_REQUEST = "bad_request"
QUOTA = "quota"
UNKNOWN = "unknown"

_RETRYABLE = {TRANSIENT_INFRA, RATE_LIMITED, NETWORK}


def classify_error(text: str, data: Optional[dict] = None) -> str:
    """把引擎原始错误串分类到 docs/05 §8.1 的 category。

    关键：内部 sandbox 的 401/500 属于 **transient_infra**（Qoder 侧基建抖动），
    不是用户 PAT 失效——只有非 sandbox 语境的 401/Unauthorized 才算 auth。
    """
    s = (text or "").lower()
    data = data or {}
    blob = (s + " " + str(data).lower())

    sandbox_ctx = "sandbox" in blob or "沙箱" in blob

    if "429" in blob or "rate limit" in blob or "too many request" in blob:
        return RATE_LIMITED
    if any(k in blob for k in ("timeout", "timed out", "connection reset", "connection aborted",
                               "urlerror", "temporarily unavailable", "econnreset")):
        return NETWORK
    if sandbox_ctx and any(k in blob for k in ("500", "internal_error", "unavailable",
                                               "401", "unauthorized", "initialization failed")):
        return TRANSIENT_INFRA          # 沙箱抖动（含内部 401/500）
    if any(k in blob for k in ("500", "502", "503", "internal_error")):
        return TRANSIENT_INFRA
    if "quota" in blob or "credit" in blob or "insufficient" in blob:
        return QUOTA
    if any(k in blob for k in ("403", "forbidden", "organization has been disabled", "account disabled")):
        return AUTH
    if "401" in blob or "unauthorized" in blob or "invalid token" in blob or "expired" in blob:
        return AUTH                     # 真·凭证问题（非 sandbox 语境）
    if "400" in blob or "invalid_request" in blob or "bad request" in blob:
        return BAD_REQUEST
    return UNKNOWN


def is_retryable(category: str) -> bool:
    return category in _RETRYABLE


# —— hollow_success：沙箱故障期会以 end_turn + 空产物收尾的「静默失败」——
_SANDBOX_MARKERS = (
    "sandbox environment initialization failed",
    "sandbox unavailable",
    "sandbox manager",
    "tools (read, write, edit, bash",
    "沙箱",
)


def looks_like_sandbox_unavailable(text: str) -> bool:
    s = (text or "").lower()
    return any(m in s for m in _SANDBOX_MARKERS)


def is_hollow_success(final_text: str, produced_artifact: bool, sandbox_error_seen: bool) -> bool:
    """end_turn 但其实没干成：见过沙箱不可用且没有真产物 → 当作可重试故障。"""
    if produced_artifact:
        return False
    if sandbox_error_seen:
        return True
    return looks_like_sandbox_unavailable(final_text)


# —— 退避（指数 + 抖动，cap 30s）——
def backoff_delay(attempt: int, base: float = 1.0, factor: float = 2.0,
                  cap: float = 30.0, jitter: float = 0.2) -> float:
    raw = min(base * (factor ** attempt), cap)
    if jitter:
        raw = raw * (1 + random.uniform(-jitter, jitter))
    return max(0.0, raw)


# —— 人话脱敏：绝不把内部地址透给用户（issue report 疑问 3）——
_INTERNAL_PATTERNS = [
    re.compile(r"https?://[\w.\-]*\.qoder\.svc[:\d]*\S*", re.I),
    re.compile(r"http://cloud-sandbox-manager\S*", re.I),
    re.compile(r"req-[a-z0-9]+", re.I),
]


def humanize_error(category: str) -> str:
    """把 category 翻成对用户的人话（原始串留在 Trace，不外泄）。"""
    return {
        TRANSIENT_INFRA: "执行后端临时波动，正在自动重试…",
        RATE_LIMITED: "执行后端有点忙，正在退避后重试…",
        NETWORK: "网络连接中断，正在重连…",
        AUTH: "执行凭证出了问题，需要你检查配置。",
        QUOTA: "执行额度可能已用尽，需要你确认。",
        BAD_REQUEST: "派发参数有误（内部问题），已记录待修。",
        "needs_human_timeout": "等你确认太久了，我先把这个任务搁置；你可以随时重新发起。",
        UNKNOWN: "执行遇到未知问题。",
    }.get(category, "执行遇到问题。")


def recovery_event(error: object, *, lang: str = "zh", may_have_changed: bool = False) -> dict:
    """把 Oopz/控制面的任意异常变成统一恢复卡；原始错误只应写日志，不进返回值。"""
    category = classify_error(str(error or ""))
    en = lang == "en"
    if category == AUTH:
        title = "Cloud run credential unavailable" if en else "云端运行凭证不可用"
        message = ("Oopz could not connect to the current cloud run account."
                   if en else "Oopz 无法连接当前云端运行账号。")
        next_step = ("Open Settings and update the run token, then try again."
                     if en else "请打开设置更新运行 Token，验证通过后再试。")
        action, action_label, retryable = "settings", ("Open Settings" if en else "打开设置"), False
    elif category == QUOTA:
        title = "Cloud run quota may be exhausted" if en else "云端运行额度可能不足"
        message = ("This request did not finish normally."
                   if en else "这次请求没有正常完成。")
        next_step = ("Check the cloud run account quota before trying again."
                     if en else "请先检查云端运行账号的额度，再决定是否重试。")
        action, action_label, retryable = "", "", False
    elif category == BAD_REQUEST:
        title = "Oopz could not process this request" if en else "Oopz 没能处理这次请求"
        message = ("The request format was rejected by the cloud service; the issue has been recorded."
                   if en else "云端服务拒绝了请求格式，内部问题已记录。")
        next_step = ("You can rephrase the request and try once more."
                     if en else "你可以换一种说法再试一次；若仍失败，请提交反馈。")
        action, action_label, retryable = "retry", ("Try Again" if en else "重试"), not may_have_changed
    elif category in (TRANSIENT_INFRA, RATE_LIMITED, NETWORK):
        title = "Cloud service is temporarily unavailable" if en else "云端服务暂时不可用"
        message = ("This response did not finish normally."
                   if en else "这次回复没有正常收口。")
        next_step = ("Refresh the project first to confirm the result before retrying."
                     if en and may_have_changed else
                     "Retry in a moment." if en else
                     "如果刚才涉及创建或修改，请先刷新项目确认结果，避免重复操作。" if may_have_changed else
                     "稍后可以安全重试。")
        action, action_label, retryable = "retry", ("Try Again" if en else "重试"), not may_have_changed
    else:
        title = "Oopz did not complete this operation" if en else "Oopz 没能完成这次操作"
        message = ("The failure has been recorded; no raw service details were exposed."
                   if en else "故障已记录，界面不会暴露内部服务信息。")
        next_step = ("Refresh the project to confirm its current state, then try again if needed."
                     if en else "请先刷新项目确认当前状态，再决定是否重试。")
        action, action_label, retryable = "", "", False
    recovery = {
        "category": category,
        "title": title,
        "message": message,
        "next_step": next_step,
        "retryable": retryable,
        "may_have_changed": bool(may_have_changed),
        "action": action if retryable or action == "settings" else "",
        "action_label": action_label if retryable or action == "settings" else "",
    }
    return {"type": "error", "text": f"{title}\n{message}\n{next_step}", "recovery": recovery}


def sanitize(text: str) -> str:
    """抹掉内部地址/请求 id，并去掉误入正文的工具调用 XML 片段。"""
    out = strip_assistant_artifacts(text or "")
    for pat in _INTERNAL_PATTERNS:
        out = pat.sub("[内部地址已隐藏]", out)
    return out


# —— assistant 正文污染：模型偶发把 Edit/Write 的 XML 参数写进 agent.message ——
_TOOL_LEAK_MARKERS = ("<parameter", "<function", "</function>", "parameter=old_string")


def looks_like_leaked_tool_call(text: str) -> bool:
    s = text or ""
    return any(m in s for m in _TOOL_LEAK_MARKERS)


def strip_assistant_artifacts(text: str) -> str:
    """去掉误入 assistant 正文的工具调用 XML（从首个泄漏标记截断）。"""
    out = text or ""
    cut = len(out)
    for marker in ("<parameter", "<function", "</function>"):
        idx = out.find(marker)
        if idx >= 0:
            cut = min(cut, idx)
    if cut < len(out):
        out = out[:cut]
    return out.rstrip()


def is_corrupt_output(text: str) -> bool:
    """end_turn 正文不可展示：工具 XML 泄漏，或明显从句子中间开头（Edit 参数残片）。"""
    raw = (text or "").strip()
    if not raw:
        return False
    if looks_like_leaked_tool_call(raw):
        return True
    head = raw[:24]
    # 常见残片：「` 标签）…」「）从而…」——缺少章节标题/功能名开头
    if head.startswith(("` ", "`\n", "）", ")")) and len(raw) > 80:
        return True
    if re.match(r"^[`\u3009\u300b\uff09]", head) and "##" not in raw[:120] and "**" not in raw[:80]:
        return True
    return False


def looks_like_deliverable(text: str) -> bool:
    """像正式交付的气泡：章节标题、较长结构化正文、明确收尾语。"""
    t = (text or "").strip()
    if not t:
        return False
    if len(t) > 240:
        return True
    if re.search(r"^#{1,3}\s", t, re.M):
        return True
    if re.search(r"\*\*[^*]+\*\*", t) and len(t) > 80:
        return True
    if re.match(r"^(搞定|完成|结论|报告|结果|以下是|更新：|已完成|好了[，,]|总结|交付)", t):
        return True
    return False


_TOOL_USE_RE = re.compile(
    r"^(请求)?使用工具\s|^(Running|Using|Calling)\s+(the\s+)?(\w+\s+)?tool",
    re.I,
)
_KNOWN_TOOLS_RE = re.compile(
    r"^(Bash|Read|Write|Edit|Grep|Glob|WebFetch|WebSearch|TodoWrite)\b",
    re.I,
)


def is_process_narration(text: str) -> bool:
    """任务页过程叙述：应收进「执行过程」折叠块，不当正式交付气泡。"""
    t = (text or "").strip()
    if not t or is_corrupt_output(t):
        return True
    if looks_like_leaked_tool_call(t):
        return True
    if _TOOL_USE_RE.search(t):
        return True
    if _KNOWN_TOOLS_RE.match(t):
        return True
    if re.match(r"^（思考中", t):
        return True
    if t == "继续执行":
        return True
    if re.match(r"^正在", t) and len(t) <= 40:
        return True
    if re.search(r"(重试|派发执行)…$", t):
        return True
    if re.match(r"^`\s*标签", t) or "<parameter" in t:
        return True
    if looks_like_deliverable(t):
        return False
    # 短进展独白（非 Markdown 章节交付）
    if len(t) <= 120 and not re.match(r"^#{1,3}\s", t):
        if re.match(
            r"^(开工|好的|收到|找到了|素材够了|Docs |文件内容被|现有报告|正在判断|让我|我先|接下来|好的，)",
            t,
        ):
            return True
    # 默认：非正式交付的短段叙述都收进过程块（避免工具往返把对话撕碎）
    if len(t) <= 200:
        return True
    return False


# —— 正式交付投影：一条长消息里也可能混入过程独白（P0 outcome contract）——
@dataclass(frozen=True)
class DeliverableProjection:
    """用户可见交付 + 被下沉到 Trace 的过程段落；原始事件本身不改写。"""

    text: str
    process_segments: tuple[str, ...] = ()

    @property
    def cleaned(self) -> bool:
        return bool(self.process_segments)


_DELIVERABLE_BLOCK_RE = re.compile(
    r"^(?:结论|结果|完成|已完成|交付|交付物|产物|验证|测试|风险|限制|建议|"
    r"下一步(?:建议|可以)?|文件|更新摘要|改动摘要|"
    r"summary|result|completed|deliverables?|verification|tests?|risks?|limitations?|next steps?)\b",
    re.I,
)
_ZH_PROCESS_BLOCK_RE = re.compile(
    r"^(?:"
    r"我(?:先|现在|接下来|需要|会|来)|"
    r"先(?:看|检查|读取|分析|搜索|打开|修改|更新|处理|确认)|"
    r"现在(?:先|来|需要|开始)?(?:看|检查|读取|分析|搜索|打开|修改|更新|处理|确认)?|"
    r"接下来(?:我)?(?:会|要|先|开始|继续|修改|检查|读取|更新|处理)|"
    r"继续(?:检查|读取|修改|更新|处理|搜索|执行)|"
    r"让我|然后(?:我)?(?:会|要|先|开始)|"
    r"开始(?:检查|读取|修改|更新|处理)|"
    r"报告(?:已|内容已)(?:读完|读取).*(?:直接|现在)|"
    r"文件写入成功(?:[。.]|$)|"
    r"内容不变[，,].*|只(?:换|改|调整)"
    r")",
)
_EN_PROCESS_BLOCK_RE = re.compile(
    r"^(?:now\s+(?:i|we)\s+(?:need|will|am going)|next\s+(?:i|we)|first\s+(?:i|we)|"
    r"then\s+(?:i|we)|let me|i(?:'ll| will| need to| am going to)|we need to|"
    r"continuing (?:to )?|checking\b|reading\b|updating\b|editing\b|searching\b)",
    re.I,
)


def _markdown_blocks(text: str) -> list[str]:
    """按空行切 Markdown，同时把 fenced code 当不可拆的一个块。"""
    blocks: list[str] = []
    current: list[str] = []
    fence = ""
    for line in (text or "").splitlines():
        stripped = line.lstrip()
        marker = stripped[:3] if stripped.startswith(("```", "~~~")) else ""
        if marker:
            if not fence:
                fence = marker
            elif marker == fence:
                fence = ""
            current.append(line)
            continue
        if not line.strip() and not fence:
            if current:
                blocks.append("\n".join(current).strip())
                current = []
            continue
        current.append(line)
    if current:
        blocks.append("\n".join(current).strip())
    return [b for b in blocks if b]


def is_process_segment(text: str) -> bool:
    """识别正式交付内部的独立过程段落；刻意保守，避免误删结论。"""
    t = (text or "").strip()
    if not t:
        return False
    if re.fullmatch(r"[.。…·\s]+", t):
        return True
    # 代码、标题、列表、引用、表格都可能是交付正文，绝不按过程删。
    if t.startswith(("```", "~~~", "#", "- ", "* ", "> ", "|")) or re.match(r"^\d+[.)]\s", t):
        return False
    if _DELIVERABLE_BLOCK_RE.match(t) or re.match(r"^\*\*[^*]+\*\*", t):
        return False
    return (
        bool(_TOOL_USE_RE.search(t) or _KNOWN_TOOLS_RE.match(t))
        or bool(_ZH_PROCESS_BLOCK_RE.match(t))
        or bool(_EN_PROCESS_BLOCK_RE.match(t))
        or bool(re.match(r"^（思考中", t))
    )


def project_deliverable(text: str) -> DeliverableProjection:
    """把混合消息投影成干净交付；被移除段落仍存在原始 ACTIVITY/RUN_EVENT 中。"""
    safe = sanitize(text or "").strip()
    if not safe:
        return DeliverableProjection("")
    kept: list[str] = []
    process: list[str] = []
    for block in _markdown_blocks(safe):
        if is_process_segment(block):
            process.append(block)
        else:
            kept.append(block)
    return DeliverableProjection("\n\n".join(kept).strip(), tuple(process))
