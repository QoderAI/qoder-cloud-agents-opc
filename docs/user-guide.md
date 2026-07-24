# User Guide / 用户指南

## 1. Connect services / 连接服务

Open Settings and add a QCA run token. Connect GitHub with a fine-grained personal access token, or configure your own OAuth App through `OPERRA_GITHUB_CLIENT_ID`.

打开设置并填写 QCA run token。GitHub 可使用 fine-grained personal access token；如果你运营自己的 OAuth App，也可通过 `OPERRA_GITHUB_CLIENT_ID` 配置。

Grant only the repositories and permissions needed for your work.

只授权工作所需的仓库与最小权限。

## 2. Create a project / 创建项目

Create a project and connect an existing GitHub repository or let Operra provision one. A project is the durable workspace; Tasks are units of desired outcome inside it.

创建项目后，可连接已有 GitHub 仓库，或由 Operra 创建仓库。Project 是长期工作空间，Task 是其中的一次目标交付。

## 3. Start a task / 发起任务

Describe the outcome, constraints, and acceptance criteria. Prefer “produce a bilingual launch page with these sections” over “work on marketing.” Attach only resources the agent is allowed to use.

说明期望结果、约束与验收标准。“制作包含这些区块的双语发布页”比“做一下营销”更容易得到稳定结果。只附加 Agent 被允许使用的资源。

## 4. Supervise / 监督执行

Use the activity view for readable progress, expand plans when you want more detail, and inspect raw traces only for diagnosis. Respond to review gates before consequential actions continue. You can follow up or interrupt an active task.

活动区默认展示人话进度；需要时展开计划，排障时再查看原始 trace。关键动作继续前需要处理审核卡点；执行中可以追问或中断。

## 5. Use the outcome / 使用结果

Review artifacts and repository changes against the acceptance criteria. Keep reusable context in the project repository so later QCA sessions can build on it.

根据验收标准检查产物与仓库变化。把可复用上下文保存在项目仓库中，让后续 QCA session 能持续利用。

## Troubleshooting / 排障

- A task that appears stuck may be waiting for review, QCA capacity, or repository access.
- Re-open Operra after a disconnect; reconciliation will query the cloud state.
- Verify the QCA token and GitHub permission scope in Settings.
- Local logs and task data are under the configured `OPERRA_HOME`.

- 任务看似停滞时，先检查是否在等待审核、QCA 容量或仓库权限。
- 断线后重新打开 Operra，系统会查询云端状态并对账。
- 在设置中验证 QCA token 与 GitHub 权限范围。
- 本地日志和任务数据位于配置的 `OPERRA_HOME`。
