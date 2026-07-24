# Operra

**The QCA-powered workspace for one-person companies.**<br>
**基于 Qoder Cloud Agents（QCA）、面向一人公司（OPC）的 AI 工作台。**

[English](#english) · [中文](#中文)

Operra turns a goal into a durable task, lets QCA work in your GitHub repository, and brings plans, approvals, progress, and artifacts back into one calm workspace.

> This is the best time to build a one-person company: cloud agents can keep working, repositories can preserve business context, and a founder can operate with the leverage of a team.

---

## English

### Why Operra

Most agent demos end at a chat transcript. A real business needs work that is inspectable, resumable, and reusable.

Operra is a task-first control plane built on [Qoder Cloud Agents](https://qoder.com/). You work with **Oopz**, the operating partner in the workspace. Operra translates intent into tasks, starts QCA sessions or deployments, keeps human approval in the loop for consequential actions, and treats the resulting files and deliverables as first-class artifacts.

Operra does not replace QCA. It gives QCA a product surface designed for everyday company operations.

### What you get

- **Task-first workspace** — projects, tasks, plans, activity, outcomes, and artifacts in one place.
- **QCA-native execution** — session creation, streaming events, follow-ups, interruption, deployment runs, and reconnect support.
- **Repository as business memory** — agents work against GitHub repositories so context and deliverables survive individual chats.
- **Human-in-the-loop controls** — review gates for actions that need judgment or approval.
- **Oopz operating partner** — a conversational front door that helps turn goals into executable work.
- **Recurring outcomes** — schedules and reusable task patterns for work that should keep happening.
- **Local control plane** — Operra runs on your machine; QCA and GitHub are contacted only for the capabilities you configure.

### How it fits together

```mermaid
flowchart LR
    U["Founder / Operator"] --> O["Operra · Oopz + Task Workspace"]
    O --> T["Task, Plan, Review & Activity"]
    T --> Q["Qoder Cloud Agents"]
    Q <--> G["Your GitHub Repository"]
    Q --> A["Artifacts & Outcomes"]
    A --> O
```

### Quick start

Requirements:

- Python 3.11 or newer
- A Qoder Cloud Agents run token from [Qoder integrations](https://qoder.com/account/integrations)
- A GitHub account; use a fine-grained personal access token in Settings, or configure your own OAuth app

macOS / Linux:

```bash
git clone https://github.com/QoderAI/oder-cloud-agents-opc.git
cd oder-cloud-agents-opc
./start.sh
```

Windows PowerShell:

```powershell
git clone https://github.com/QoderAI/oder-cloud-agents-opc.git
cd oder-cloud-agents-opc
.\start.ps1
```

Open <http://127.0.0.1:8848>. The launcher creates an isolated `.venv`, installs pinned dependencies, and stores workspace data outside the repository in `~/Operra` or `%USERPROFILE%\Operra`.

Optional environment variables:

```bash
OPERRA_HOME=/path/to/workspace PORT=9000 ./start.sh
```

Set `OPERRA_GITHUB_CLIENT_ID` only when you operate your own GitHub OAuth App. You can always use a fine-grained GitHub token from Settings instead.

To update:

```bash
git pull --ff-only
./start.sh
```

### Development

```bash
python3.11 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
python scripts/e2e_ui.py           # installs/uses Playwright Chromium
```

The default test suite uses fixtures and does not require a live QCA token. See [Architecture](docs/architecture.md), [QCA runtime](docs/qca-runtime.md), and the [User guide](docs/user-guide.md).

### Security and data boundary

Never commit QCA or GitHub credentials. Operra prefers the operating-system credential vault and keeps project/task data in `OPERRA_HOME`, not in this source tree. Configured actions may send task context to QCA and repository content to GitHub. Read [SECURITY.md](SECURITY.md) and [PRIVACY.md](PRIVACY.md) before using sensitive data.

### Project status

Operra is an early open-source product, ready for source-based local use and contribution. The core QCA task lifecycle works; packaging, broader platform polish, and a plugin ecosystem are still evolving. Honest feedback and focused pull requests are welcome.

### Contributing

Start with [CONTRIBUTING.md](CONTRIBUTING.md) and our [Code of Conduct](CODE_OF_CONDUCT.md). If you are building for an OPC workflow, describe the user outcome first—then the agent mechanics.

Apache License 2.0. See [LICENSE](LICENSE).

---

## 中文

### 为什么做 Operra

多数 Agent 演示止步于一段聊天记录，但真实经营需要的是可检查、可恢复、可复用的工作。

Operra 是一个以 Task 为核心、构建在 [Qoder Cloud Agents](https://qoder.com/) 之上的控制面。你通过工作台里的运营搭档 **Oopz** 发起目标；Operra 将意图组织成任务，启动 QCA session 或 deployment，把计划、审批、进度和最终产物带回同一个工作空间。

Operra 不替代 QCA。它为 QCA 提供了一套面向日常经营的产品界面。

### 为什么现在是最佳时机

云端 Agent 已经能够持续工作，GitHub 仓库可以成为长期业务记忆，而一个创始人第一次有机会用接近团队的杠杆经营公司。**现在正是构建一人公司（OPC）的最佳时间。**

### 核心能力

- **Task-first 工作台**：在一个地方管理项目、任务、计划、活动、结果与产物。
- **QCA 原生执行**：支持 session 创建、事件流、追问、中断、deployment 运行与断线恢复。
- **仓库即业务记忆**：Agent 在 GitHub 仓库中工作，业务上下文与交付物不再困在单次对话里。
- **Human-in-the-loop**：对需要判断或授权的关键动作保留人工审核卡点。
- **Oopz 运营搭档**：用自然语言把经营目标逐步变成可执行工作。
- **持续性结果**：通过日程与可复用任务模式承接周期性工作。
- **本地控制面**：Operra 在你的电脑上运行；只有你配置并使用相应能力时才会连接 QCA 与 GitHub。

### 快速开始

你需要：

- Python 3.11 或更高版本
- 从 [Qoder integrations](https://qoder.com/account/integrations) 获取 QCA run token
- GitHub 账号；可在设置中使用 fine-grained personal access token，或配置自己的 OAuth App

macOS / Linux：

```bash
git clone https://github.com/QoderAI/oder-cloud-agents-opc.git
cd oder-cloud-agents-opc
./start.sh
```

Windows PowerShell：

```powershell
git clone https://github.com/QoderAI/oder-cloud-agents-opc.git
cd oder-cloud-agents-opc
.\start.ps1
```

打开 <http://127.0.0.1:8848>。启动脚本会创建隔离的 `.venv`、安装锁定版本的依赖，并将工作区数据放在源码仓库之外的 `~/Operra` 或 `%USERPROFILE%\Operra`。

需要自定义工作区或端口时：

```bash
OPERRA_HOME=/path/to/workspace PORT=9000 ./start.sh
```

只有在你运营自己的 GitHub OAuth App 时才需要设置 `OPERRA_GITHUB_CLIENT_ID`；也可以直接在设置页使用 fine-grained GitHub token。

更新源码：

```bash
git pull --ff-only
./start.sh
```

### 开发与贡献

```bash
python3.11 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
python scripts/e2e_ui.py
```

默认测试使用 fixture，不要求真实 QCA token。更多信息见[架构说明](docs/architecture.md)、[QCA 运行时](docs/qca-runtime.md)与[用户指南](docs/user-guide.md)。

Operra 目前是一个可从源码本地运行、欢迎共同建设的早期开源产品。核心 QCA 任务生命周期已经可用；安装体验、跨平台细节和插件生态仍在演进。

提交贡献前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。描述新能力时，请先说明它为 OPC 用户交付什么结果，再说明 Agent 如何实现。

安全与数据边界见 [SECURITY.md](SECURITY.md) 和 [PRIVACY.md](PRIVACY.md)。

本项目采用 Apache License 2.0，详见 [LICENSE](LICENSE)。
