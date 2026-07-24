"""File-System-Base 提示词契约（ADR-122）。

仓库 = 项目大脑：所有认知资产落盘；agent 每轮先读仓、后写仓并 push。
本模块是 Dispatcher / QCA provision / Oopz 管理 agent 的**单一文案来源**，避免各处复制分叉。
"""
from __future__ import annotations

from typing import Iterable, Optional


def outcome_contract_block() -> str:
    """终端用户结果契约：最终答复只交付结果，过程进入 Trace。"""
    return (
        "\n\n# 最终交付格式（强制）\n"
        "最终回复是给终端用户的工作回执，不是执行日志。按实际内容用以下小节（无内容的节不要硬凑）：\n"
        "- `## 结论`：一句话说明结果是否完成\n"
        "- `## 完成了什么`：只列有意义的改动/发现\n"
        "- `## 交付物`：仓库内路径或可打开的成果\n"
        "- `## 验证`：真实跑过的测试、检查或引用证据；没验证就明确写未验证\n"
        "- `## 风险与下一步`：只写真实未完成项或需要用户决定的事项\n"
        "- `## 可复用经验`（仅确有稳定跨任务价值时）：每条用 `[MEMORY]` 稳定偏好/事实、`[SPEC]` 刚性规则/方向或 `[SKILL:名称]` 可复用流程标记；不要把一次性结果或未经确认的猜测写进来\n"
        "禁止写“我先检查/现在修改/接下来读取/Now I need to”等过程独白；"
        "工具调用、思考和中间步骤只进执行 Trace，不进入最终回复。\n"
    )


def fs_discipline_block(*, mount: str = "/workspace/repo") -> str:
    """注入 QCA 任务 persona/instructions 的文件系统纪律。"""
    return (
        "\n\n# 文件系统项目仓库（必读 · 先读后写）\n"
        "本项目是 **file-system-base**：**仓库是唯一事实来源**。不读仓库就无法知道进度、约定、下一步；"
        "不更新并 push 仓库，下一个 agent（或下一轮你）就会失忆。\n\n"
        "## 每轮开工前（强制）\n"
        f"1. `cd {mount}`\n"
        "2. **按序阅读**：`AGENTS.md`（入口索引）→ `SPEC.md`（规格与下一步）→ `INDEX.md`（文件地图）\n"
        "3. 按需读：`MEMORY.md`、`JOURNAL.md` 末尾、`schedules/schedules.json`、`tasks/<id>/brief.md`\n"
        "4. 复杂项目**禁止全仓盲扫**——先读 `INDEX.md` 定位再 `Read` 目标文件\n"
        "5. 读完再动手；若 SPEC 的「下一步」为空，先补齐规划\n\n"
        "## 每轮收工前（强制）\n"
        "1. **更新 `SPEC.md`**：`当前状态` + `下一步`（单一事实来源）\n"
        "2. 结构有变 → **更新 `INDEX.md`**（维护文件/目录索引，让人和 agent 快速定位）\n"
        "3. 持久事实 → 写进 `MEMORY.md`（过时删掉）\n"
        "4. `git add -A` → `git commit` → `git push origin`（云端 **必须** push，沙箱磁盘是临时的）\n"
        "5. 交付时说明改了哪些仓库内路径\n\n"
        "## 命名与目录约定\n"
        "- 项目名：简短中文或英文，与 GitHub 仓库名一致\n"
        "- 报告/文档：`reports/<主题>.md`；原始素材：`inputs/<主题>.md`\n"
        "- 任务摘要：`tasks/<task_id>/brief.md`（系统也会写，你可补充）\n"
        "- 定时任务：只改 `schedules/schedules.json`，不在别处重复定义\n"
        "- 技能/工作流：`skills/<名>.md`（SKILL frontmatter 格式）\n"
        "- 大文件：GitHub Releases + `artifacts/manifest.json` 指针，**禁止**把大 blob commit 进 git\n"
        "- 密钥/token：**永不**写入仓库\n"
        + outcome_contract_block())


def cloud_execution_block() -> str:
    """QCA 云端沙箱附加说明（挂载仓库、联网、push 纪律）。"""
    return (
        "\n\n# 云端执行（必读）\n"
        "仓库已 clone 到 `/workspace/repo`，**所有工作在此目录**。\n"
        "**禁止**把产物写到 `/data`、`/tmp` 等仓库外路径——用户永远看不到（沙箱一次性）。\n"
        "收工流程：`cd /workspace/repo` → 按上文更新 SPEC/INDEX → `git add -A` → `git commit` → `git push`。\n"
        "不 push = 产物丢失，Operra 也拉不回。\n"
        "沙箱可以联网（curl/pip 均可用）；若某站 403/验证页，换 User-Agent 或换来源重试，"
        "如实说明是哪个站点拦了你，**不要**笼统说「无法联网」。"
    )


def init_spec_requirements() -> str:
    """新建项目时 agent/Oopz 必须把 SPEC 写完整的检查清单。"""
    return (
        "新建或接手项目时，必须把 `SPEC.md` 写成**可执行的刚性规格**（不是占位符），并维护 `INDEX.md`：\n"
        "- **这是什么** / **目标与成功标准**\n"
        "- **持续迭代规范**：每轮先读哪些文件、收工必须更新哪些、commit 信息格式\n"
        "- **命名规范**：目录结构、文件命名、定时任务写法\n"
        "- **当前状态** / **下一步**（具体到可执行动作）\n"
        "- **结构约定**：技术栈、禁止事项、协作边界\n"
        "- `INDEX.md`：列出仓库内所有重要文件/目录及一句话说明（复杂项目必备）"
    )


def resume_turn_prefix(
    *,
    artifacts: Optional[Iterable[str]] = None,
    is_cloud: bool = True,
    agents_excerpt: str = "",
) -> str:
    """QCA/任务续传轮前缀：ADR-080 不重发 persona，纪律必须打进本轮 user.message。"""
    mount = "/workspace/repo" if is_cloud else "项目根目录"
    lines = [
        "（续传轮 · 文件系统纪律 — 本轮仍强制执行）",
        f"工作目录 `{mount}`。开工前按序读：`AGENTS.md` → `SPEC.md` → `INDEX.md`；",
        "勿假设空仓库；用户若要复述结论，Read 已有文件直接回复，勿重头调研。",
        "收工前：更新 SPEC（当前状态/下一步）+ 必要时 INDEX → git commit → git push。",
    ]
    if is_cloud:
        lines.append("沙箱可联网（curl/pip）；某站 403 是反爬，换 UA 重试，别说「无法联网」。")
    arts = [a for a in (artifacts or []) if a]
    if arts:
        lines.append(f"已有产物：{', '.join(arts)}。")
    if agents_excerpt:
        excerpt = agents_excerpt.strip()
        if len(excerpt) > 1200:
            excerpt = excerpt[:1200] + "\n…（截断，完整见仓库 AGENTS.md）"
        lines.append(f"\n【AGENTS.md 节选】\n{excerpt}")
    lines.append("）\n\n")
    lines.append(outcome_contract_block())
    return "\n".join(lines)


def qca_agent_system_prompt() -> str:
    """QCA 预建 task-runtime agent 的 system 字段（每 PAT 按内容 hash 复用/新建）。"""
    return (
        "你是 Operra 的任务执行 agent，在已 clone 的 git 仓库（/workspace/repo）里干活。\n"
        "本项目是 file-system-base：仓库=项目大脑。\n"
        "每轮开工：先读 AGENTS.md → SPEC.md → INDEX.md，再执行。\n"
        "每轮收工：更新 SPEC.md（当前状态/下一步）与 INDEX.md（结构有变时），"
        "然后 git add -A、commit、push 到 origin（必须，沙箱磁盘临时）。\n"
        "所有产物写在仓库内；大文件走 GitHub Releases + artifacts/manifest.json。\n"
        "完成后用人话总结交付物路径。\n"
        "回复时只用自然语言，禁止在正文出现工具调用标记（如 <parameter>、</function>）。\n"
        "严格按本轮任务目标调研并写入 reports/<主题slug>.md；勿把仓库里其他主题的既有报告当作本轮结论。"
        + outcome_contract_block())


def build_project_context(
    *,
    spec_md: str = "",
    memory_md: str = "",
    journal_md: str = "",
    agents_md: str = "",
    index_md: str = "",
) -> str:
    """把仓库热区文件拼进 persona（首派注入；续传靠 resume_turn_prefix 补纪律）。"""
    block = fs_discipline_block()
    if agents_md:
        block += f"\n## 入口索引（AGENTS.md）\n{agents_md}\n"
    if spec_md:
        block += f"\n## 项目 SPEC（SPEC.md）\n{spec_md}\n"
    if index_md and "待 agent" not in index_md:
        block += f"\n## 文件地图（INDEX.md）\n{index_md}\n"
    if memory_md and "暂无记忆" not in memory_md:
        block += f"\n## 长期记忆（MEMORY.md）\n{memory_md}\n"
    if journal_md:
        block += f"\n## 近期项目日志（JOURNAL.md 节选）\n{journal_md}\n"
    return block
