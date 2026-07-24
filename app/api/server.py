"""FastAPI 服务（ADR-009）：REST 命令面 + SSE 实时事件流 + 静态 UI。

「对话能做的 = UI 能做的」：UI 只是发 REST + 订阅 SSE，所有动作经 Operator。
任务执行固定使用 Qoder Cloud Agents。
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import zlib
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.fs.store import FsStore
from app.version import version as current_version
from app.store.resource_store import ResourceStore
from app.config.store import ConfigStore
from app.config.service import ConfigService
from app.services.task_service import TaskService
from app.services.project_service import ProjectService
from app.services.project_pulse import ProjectPulseService
from app.api.project_evidence import build_project_evidence_router
from app.api.update import build_update_router
from app.dispatch.dispatcher import Decision, Dispatcher
from app.engine.registry import EngineRegistry, CLOUD_QCA
from app.engine.resilience import recovery_event
from app.operator.operator import Operator
from app.operator.capabilities import build_capability_snapshot
from app.domain.events import EventType
from app.domain.task import bucket_of, TERMINAL, TaskStatus, VisibleBucket
from app.domain.resource import ResourceType
from app.domain import schedule as _sched
from app.dispatch.scheduler import Scheduler
from app.log import get_logger
from app.security.credential_vault import CredentialVault

log = get_logger("api")

WS_DEFAULT = "ws_default"
# 允许上传的参考文件类型（文本类；参考 QCA Files API「拒二进制」的要求）
_ALLOWED_UPLOAD_EXT = {
    ".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml",
    ".xml", ".html", ".htm", ".css", ".scss", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".vue",
    ".py", ".java", ".go", ".rs", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".rb", ".php",
    ".kt", ".swift", ".r", ".sh", ".bash", ".zsh", ".sql", ".toml", ".ini", ".cfg", ".conf",
    ".properties", ".log", ".tex", ".srt", ".vtt",
}
_STATIC = Path(__file__).parent / "static"
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DATA = _PROJECT_ROOT / "data"
_PRODUCT_KNOWLEDGE_DOC = _PROJECT_ROOT / "docs" / "09-how-operra-works.md"
_ABOUT_DOC = _PROJECT_ROOT / "docs" / "10-user-guide.md"
# 开源版默认只把反馈可靠保存在本机；部署者可显式配置反馈仓或 webhook。
_DEFAULT_FEEDBACK_REPO = ""

# ---- 反馈/日志辅助（支柱②③）：采集日志尾巴并脱敏，转发到云端意见代理 ----
import re as _re_mod
_SECRET_RES = [
    _re_mod.compile(r"github_pat_[A-Za-z0-9_]+"),
    _re_mod.compile(r"gh[posru]_[A-Za-z0-9]+"),
    _re_mod.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"),
    _re_mod.compile(r"sk-[A-Za-z0-9]+"),
    _re_mod.compile(r"xox[baprs]-[A-Za-z0-9-]+"),
]


def _migrate_skills_to_files(store, resources) -> None:
    """一次性迁移（ADR-110 file-system-base）：把 SQLite 里技能的正文补写进对应仓库 skills/
    （项目级→项目仓库；工作区级→隐藏 workspace 系统项目）。文件已存在不动（文件为事实源）；
    任何失败只记日志、不阻断启动。DB 行保留作索引/引擎引用缓存。"""
    if not (hasattr(store, "list_skill_files") and hasattr(store, "write_skill_file")):
        return
    try:
        from app.domain.resource import ResourceType as _RT
        for r in resources.all_of_type(_RT.SKILL):
            pid = r.project_id
            if not pid and hasattr(store, "get_or_create_workspace"):
                pid = store.get_or_create_workspace(r.workspace_id)
            if not pid:
                continue
            existing = {s["name"] for s in store.list_skill_files(pid)}
            if r.name in existing:
                continue
            p = r.payload or {}
            store.write_skill_file(pid, r.name, p.get("instructions", ""),
                                   skill_id=p.get("skill_id", ""), qca_type=p.get("qca_type", ""))
    except Exception as e:  # noqa: BLE001
        get_logger("api").warning("skill 文件迁移失败（不阻断启动）: %s", e)


def _scrub_secrets(s: str) -> str:
    for r in _SECRET_RES:
        s = r.sub("«redacted»", s)
    return s


def _log_file() -> Path:
    from app.log import log_directory
    return log_directory() / "operra.log"


_SENSITIVE_UPLOAD_NAMES = {
    ".env", ".env.local", ".env.production", "credentials.json", "secrets.json",
    "id_rsa", "id_ed25519", "known_hosts",
}
_SENSITIVE_UPLOAD_PATTERNS = (
    _re_mod.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    _re_mod.compile(r"github_pat_[A-Za-z0-9_]{16,}"),
    _re_mod.compile(r"gh[posru]_[A-Za-z0-9]{16,}"),
    _re_mod.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{16,}"),
    _re_mod.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
)


def _sensitive_upload_reason(name: str, content: str) -> str:
    """只拦高置信秘密，避免普通代码里的 `token` 字样被误伤。"""
    base = os.path.basename(name or "").lower()
    if base in _SENSITIVE_UPLOAD_NAMES or base.endswith((".pem", ".key", ".p12", ".pfx")):
        return "文件名看起来是凭证或私钥"
    if any(pattern.search(content or "") for pattern in _SENSITIVE_UPLOAD_PATTERNS):
        return "文件内容包含可识别的访问凭证或私钥"
    return ""


def _is_legacy_migration_target(root: str) -> bool:
    """Only established default homes may import repository-era local state."""
    resolved = Path(root).expanduser().resolve()
    return resolved in {(_DATA / "workspace").resolve(), (Path.home() / "Operra").resolve()}


def _default_db_path(root: str) -> str:
    """默认把 SQLite 放进用户工作区；只向既有默认目录迁移旧库。"""
    meta = Path(root).expanduser() / ".operra"
    meta.mkdir(parents=True, exist_ok=True)
    try:
        meta.chmod(0o700)
    except OSError:
        pass
    target = meta / "operra.db"
    legacy = _DATA / "operra.db"
    if (_is_legacy_migration_target(root) and not target.exists() and legacy.exists()
            and legacy.resolve() != target.resolve()):
        try:
            shutil.copy2(legacy, target)
            log.info("copied legacy database to durable workspace: %s", target)
        except OSError as exc:
            log.warning("legacy database copy skipped: %s", exc)
    return str(target)


def _feedback_dir() -> Path:
    configured = os.environ.get("OPERRA_FEEDBACK_DIR")
    if configured:
        return Path(configured)
    home = os.environ.get("OPERRA_HOME")
    return (Path(home) / ".operra" / "feedback") if home else (_DATA / "feedback")


def _tail_logs(max_bytes: int = 50_000) -> str:
    try:
        f = _log_file()
        if not f.exists():
            return "(no log file)"
        data = f.read_bytes()
        if len(data) > max_bytes:
            data = data[-max_bytes:]
        return _scrub_secrets(data.decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001
        return "(failed to read logs)"


def _forward_feedback(url: str, bundle: dict) -> bool:
    import urllib.request
    try:
        req = urllib.request.Request(
            url, data=json.dumps(bundle, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "Operra-Feedback"}, method="POST")
        with urllib.request.urlopen(req, timeout=6) as resp:
            return 200 <= getattr(resp, "status", 200) < 300
    except Exception as e:  # noqa: BLE001
        log.warning("feedback forward failed url=%s: %s", url, e)
        return False


def _feedback_issue_body(bundle: dict) -> str:
    lines = [
        bundle.get("text", ""), "",
        f"- kind: `{bundle.get('kind')}`",
        f"- version: `{bundle.get('version')}`",
        f"- platform: `{bundle.get('platform')}`",
        f"- context: `{bundle.get('context')}`",
        f"- id: `{bundle.get('id')}`  ts: `{bundle.get('ts')}`",
    ]
    if bundle.get("logs"):
        lines += ["", "<details><summary>recent logs (secrets scrubbed)</summary>", "",
                  "```", bundle["logs"][-8000:], "```", "</details>"]
    return "\n".join(lines)


def _feedback_public_key(repo: str, pat: str) -> dict:
    """从公共 relay 仓读取 RSA JWK；客户端只拿公钥，不携带中心写密钥。"""
    import base64
    import urllib.request
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/contents/feedback-public-key.json",
        headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {pat}",
                 "User-Agent": "Operra-Feedback"})
    with urllib.request.urlopen(req, timeout=6) as resp:
        doc = json.loads(resp.read().decode("utf-8"))
    return json.loads(base64.b64decode((doc.get("content") or "").replace("\n", "")).decode("utf-8"))


def _forward_feedback_issue(repo: str, bundle: dict, pat: str) -> bool:
    """用用户 PAT 建**加密** public issue；明文仅在私有 intake 出现（ADR-145）。"""
    if not pat:
        return False
    from app.git.github import create_issue, GithubError
    from app.feedback_crypto import seal_json
    kind = bundle.get("kind", "bug")
    private_title = "[{}] {}".format(kind, (bundle.get("text", "").strip().splitlines() or [""])[0][:80])
    try:
        envelope = seal_json({"title": private_title, "body": _feedback_issue_body(bundle),
                              "labels": ["fb:" + kind]}, _feedback_public_key(repo, pat))
        # 普通 public issue 创建者通常不能给仓库标签；分类只放在密文内，Action 解密后给私仓加。
        create_issue(pat, repo, f"Encrypted Operra feedback · {bundle.get('id', '')}", envelope)
        return True
    except GithubError as e:
        log.warning("feedback issue create failed repo=%s: %s", repo, e)
        return False
    except Exception as e:  # noqa: BLE001
        # 网络、公钥尚未部署等属于 outbox 可恢复失败，不应以崩溃栈污染用户日志。
        log.warning("feedback issue delivery deferred repo=%s: %s", repo, e)
        return False


class MessageIn(BaseModel):
    # 必须定义在模块级：配合 `from __future__ import annotations`，
    # FastAPI 才能用 get_type_hints 从模块全局解析这个 body 模型（局部类会被当成 query 参数）。
    text: str
    workspace_id: str = WS_DEFAULT
    source: str = "operator_chat"
    lang: str = "zh"
    conversation_id: str = ""          # Oopz 多会话：隔离底层 QCA Session（ADR-140）


class ResourceIn(BaseModel):
    type: str                      # env_var | mcp | skill | file
    name: str
    payload: dict = {}
    secret: Optional[bool] = None
    workspace_id: str = WS_DEFAULT
    project_id: Optional[str] = None   # None = 工作区级；给定 = 该项目专属


class ResourceUpdateIn(BaseModel):
    # 二次更新：payload 里给的 key 覆盖、没给的沿用旧值（密文留空＝不改）；clear_auth 显式清 MCP 鉴权头
    payload: dict = {}
    clear_auth: bool = False


class FileUploadIn(BaseModel):
    name: str
    content: str = ""


class SkillRegisterIn(BaseModel):
    name: str
    instructions: str
    description: str = ""
    workspace_id: str = WS_DEFAULT
    project_id: Optional[str] = None


class SkillUploadIn(BaseModel):
    zip_b64: str                       # 技能 zip 包（base64；内含 SKILL.md + 可选脚本/参考）
    workspace_id: str = WS_DEFAULT
    project_id: Optional[str] = None


class ScheduleIn(BaseModel):
    goal: str
    kind: str = "interval"             # interval | daily | weekly
    minutes: int = 60                  # interval：间隔分钟
    at: str = "09:00"                  # daily/weekly：HH:MM
    weekday: int = 0                   # weekly：0=周一 … 6=周日
    qca_model: str = ""                # QCA 执行模型（每次触发建的任务沿用；空=默认）
    run_mode: str = "new_task"         # new_task | continue_task
    target_artifact: str = ""          # 项目内目标交付物；continue_task 必填


class ProjectIn(BaseModel):
    name: str
    goal: str = ""
    workspace_id: str = WS_DEFAULT
    # GitHub 绑定（ADR-116 必绑）：remote=链接已有；否则自动建（repo_name=英文仓库名，空则从项目名转）
    create_repo: bool = False
    remote: str = ""
    repo_name: str = ""    # 英文仓库名（自动建仓时用；ADR-116 追补：中文项目名起英文仓名）
    pat: str = ""          # 项目级 PAT 覆盖（空=用 workspace 默认）


class GithubSettingsIn(BaseModel):
    pat: str
    workspace_id: str = WS_DEFAULT


class QcaSettingsIn(BaseModel):
    pat: str
    workspace_id: str = WS_DEFAULT


class ProjectGitIn(BaseModel):
    remote: Optional[str] = None
    pat: Optional[str] = None
    create_repo: bool = False


class ConnectStartIn(BaseModel):
    workspace_id: str = WS_DEFAULT


class ConnectPollIn(BaseModel):
    device_code: str = ""  # legacy client compatibility; persisted server flow wins
    workspace_id: str = WS_DEFAULT


class TaskMessageIn(BaseModel):
    text: str


class ChatIn(BaseModel):
    workspace_id: str = "ws_default"
    ctx: str = "ws"            # "ws"（工作台）或 "p:<project_id>"
    messages: list = []


class ChatThreadCreateIn(BaseModel):
    workspace_id: str = WS_DEFAULT
    ctx: str = "ws"
    title: str = ""


class ChatThreadUpdateIn(BaseModel):
    workspace_id: str = WS_DEFAULT
    ctx: str = "ws"
    title: Optional[str] = None
    memory: Optional[str] = None
    archived: Optional[bool] = None


class ChatThreadMessagesIn(BaseModel):
    workspace_id: str = WS_DEFAULT
    ctx: str = "ws"
    messages: list = []


class FeedbackIn(BaseModel):
    kind: str = "bug"          # bug | idea | annoyance
    text: str = ""
    include_logs: bool = True
    context: str = ""          # 当前页面/路由等，可选
    workspace_id: str = WS_DEFAULT


class ClarifyIn(BaseModel):
    goal: str
    project_id: str = ""
    workspace_id: str = WS_DEFAULT


class TaskCreateIn(BaseModel):
    goal: str
    project_id: str
    clarification: str = ""
    file_name: str = ""
    file_content: str = ""
    qca_model: str = ""          # QCA model id；创建后不可变更
    workspace_id: str = WS_DEFAULT


def build_app(db_path: Optional[str] = None, workspace_root: Optional[str] = None) -> FastAPI:
    root = workspace_root or os.environ.get("OPERRA_HOME") or str(_DATA / "workspace")
    db = db_path or os.environ.get("OPERRA_DB") or _default_db_path(root)
    _is_memory = db == ":memory:"
    if db != ":memory:":
        Path(db).expanduser().parent.mkdir(parents=True, exist_ok=True)
    # 项目/任务走文件系统（项目=git 文件夹，状态落盘，ADR-019）；资源/配置暂留 SQLite
    store = FsStore(root)
    vault = CredentialVault(enabled=False if db == ":memory:" else None)
    resources = ResourceStore(db, credential_vault=vault)
    config = ConfigService(ConfigStore(db), resources, credential_vault=vault)   # Oopz 一号管理员配置中枢（ADR-018）
    if db != ":memory:":
        try:
            Path(db).expanduser().chmod(0o600)
        except OSError:
            pass
    if config.purge_placeholder_github_pat(WS_DEFAULT):
        log.warning("cleared placeholder GitHub token from workspace %s", WS_DEFAULT)
    # 已保存的 QCA PAT（用户在设置里填的）优先注入运行时,供 EngineRegistry / Oopz 使用
    _saved_qca = config.get_qca_pat(WS_DEFAULT)
    from app.engine.qca_endpoint import apply_region
    apply_region(config.get_qca_region(WS_DEFAULT))
    if _saved_qca:
        os.environ["QODER_PAT"] = _saved_qca
    svc = TaskService(store)
    projects = ProjectService(store)                     # 项目抽象（ADR-017）
    project_pulse = ProjectPulseService(store)           # 最近一次有价值成果（ADR-142）
    _migrate_skills_to_files(store, resources)           # 一次性：DB 技能正文补写进仓库 skills/（ADR-110）
    if hasattr(store, "ensure_scaffold"):                # 存量项目补齐 AGENTS/SPEC/JOURNAL/MEMORY（幂等）
        for _p in store.list_projects():
            try:
                store.ensure_scaffold(_p.id)
            except Exception:  # noqa: BLE001
                pass
    dispatcher = Dispatcher(svc, registry=EngineRegistry(),
                            resources=resources, config_service=config)
    operator = Operator(svc, dispatcher, config_service=config, project_service=projects)
    # LUI 对话入口（ADR-020 用途B · ADR-123 Oopz 默认云端 QCA）：
    #   cloud（默认）→ CloudXiaoO：QCA 会话 + custom-tool 桥，只管工作台、不执行任务
    #   0 / rules   → 规则版 Operator（e2e / --fast）
    def _resolve_lui_mode(ws: str) -> str:
        raw = os.environ.get("OPERRA_LUI_AGENT")
        if raw is not None:
            if raw in ("0", "rules"):
                return "rules"
            if raw == "cloud":
                return "cloud"
        return config.get_lui_engine(ws)

    _lui_mode = _resolve_lui_mode(WS_DEFAULT)
    lui_agent = None

    def _adopt_remote(project_id: str, remote: str, workspace_id: str, pat_override: str = ""):
        """绑定 remote 后：非空仓库→并入内容；空仓库→seed scaffold。失败向上抛，由调用方回滚。"""
        token = config.resolve_github_token(workspace_id, pat_override, project_id=project_id)
        if not remote or not hasattr(store, "project_dir"):
            raise ValueError("缺少远程仓库地址")
        if remote.startswith(("http://", "https://")) and not token:
            raise ValueError("远程 GitHub 仓库需要有效凭证")
        from app.git import sync
        pdir = store.project_dir(project_id)
        if not pdir:
            raise ValueError("项目目录不存在")
        status = sync.adopt_remote(pdir, remote, token)
        store.ensure_scaffold(project_id)
        return status

    def _dispatch_bg(task_id: str) -> None:
        def _run():
            try:
                log.info("dispatch_bg start task=%s", task_id)
                status = dispatcher.run_task(task_id)
                log.info("dispatch_bg done task=%s status=%s", task_id, status)
            except KeyError:
                # 用户允许删除任意状态 Task；后台线程晚一步写事件时，已删除是正常终止，不是系统故障。
                if store.get_task(task_id) is None:
                    log.info("dispatch_bg stopped task=%s (task deleted)", task_id)
                else:
                    log.exception("dispatch_bg FAILED task=%s", task_id)
            except Exception:  # noqa: BLE001  线程里别让异常逃逸（会静默杀线程）——但要留痕
                log.exception("dispatch_bg FAILED task=%s", task_id)
        threading.Thread(target=_run, daemon=True).start()

    scheduler = Scheduler(store, svc, _dispatch_bg, workspace=WS_DEFAULT)   # 定时任务（ADR-082）
    _cloud_schedule_mirrors: set[str] = set()
    _cloud_schedule_syncing: set[str] = set()
    _cloud_schedule_lock = threading.Lock()
    _schedule_repo_lock = threading.Lock()

    def _schedule_provider() -> str:
        """生产固定走 QCA；local_legacy 只供迁移测试，不作为用户配置项暴露。"""
        return os.environ.get("OPERRA_SCHEDULE_PROVIDER", _sched.QCA_DEPLOYMENT)

    def _schedule_repo(s: _sched.Schedule):
        g = store.get_project_git(s.project_id) if hasattr(store, "get_project_git") else {}
        remote = (g.get("remote") or "").strip()
        token = config.resolve_github_token(WS_DEFAULT, g.get("pat", ""), project_id=s.project_id)
        return remote, token

    def _push_schedule_state(s: _sched.Schedule, message: str) -> tuple[bool, str]:
        """把版本化的计划意图/云投影推回项目仓，避免 clone 后读到过期规则。"""
        remote, token = _schedule_repo(s)
        if not remote:
            return False, "项目尚未绑定 GitHub 仓库"
        if not token:
            return False, "项目缺少可用 GitHub 授权"
        from app.git import sync as _gs
        # Run mirror 与周期 reconcile 都在后台线程；同一项目的 git 操作必须串行，
        # 否则两个终态事件可能同时 commit/push 同一个 schedules.json。
        with _schedule_repo_lock:
            current = store.get_schedule(s.id)
            if current and current.get("sync_error"):
                store.update_schedule(s.id, sync_error="")
            result = _gs.sync_push_detailed(store.project_dir(s.project_id), remote, token, message)
        return bool(result.ok), result.message or ""

    def _persist_schedule_projection(s: _sched.Schedule, message: str) -> None:
        """把当前（而非调用方的旧快照）持久化；失败留在本地等待后续重试。"""
        current = store.get_schedule(s.id)
        if not current:
            return
        ok, detail = _push_schedule_state(_sched.Schedule.from_dict(current), message)
        if not ok:
            store.update_schedule(s.id, sync_error=detail or "计划运行记录同步失败")

    def _schedule_adapter(s: _sched.Schedule):
        return dispatcher.registry.get(qca_model=s.qca_model or None)

    def _cloud_schedule_prompt(s: _sched.Schedule) -> str:
        goal = Scheduler._maintenance_goal(s) if s.target_artifact else s.goal
        return (
            f"这是 Operra 云端周期计划 {s.id} 的一次运行。\n\n{goal}\n\n"
            "开工前读取仓库 AGENTS.md、SPEC.md、INDEX.md、MEMORY.md 和已有交付物；"
            "完成后更新项目事实源并 commit、push。每次运行都是新的 QCA Session，"
            "连续性以仓库中的项目大脑和同一目标交付物为准。"
        )

    def _deployment_projection(dep: dict) -> dict:
        ds = dep.get("schedule") or {}
        upcoming = ds.get("upcoming_runs_at") or []
        return {
            "deployment_id": dep.get("id", ""),
            "cloud_status": dep.get("status", ""),
            "enabled": dep.get("status") == "active",
            "next_run": upcoming[0] if upcoming else "",
            "last_run": ds.get("last_run_at", ""),
            "sync_error": "",
        }

    def _deployment_body(s: _sched.Schedule, adapter, remote: str, token: str) -> dict:
        project = store.get_project(s.project_id)
        name = f"Operra · {project.name if project else s.project_id} · {s.id}"[:256]
        body = {
            "name": name,
            "description": s.goal[:500],
            "agent": adapter.agent_id,
            "environment_id": adapter.environment_id,
            "schedule": {"type": "cron", "expression": _sched.cron_expression(s),
                         "timezone": s.timezone},
            "initial_events": [{"type": "user.message", "content": [
                {"type": "text", "text": _cloud_schedule_prompt(s)}]}],
            "resources": [{"type": "github_repository", "url": remote,
                           "authorization_token": token, "mount_path": "/workspace/repo"}],
            "metadata": {"operra_schedule_id": s.id, "operra_project_id": s.project_id,
                         "run_mode": s.run_mode, "target_artifact": s.target_artifact},
            # QCA 的 origin 不保存明文凭证；GH_TOKEN 同时供 push / Release 通道使用。
            "environment_variables": f"GH_TOKEN={token}",
        }
        return body

    def _update_cloud_run(schedule_id: str, cloud_run_id: str, **changes) -> None:
        raw = store.get_schedule(schedule_id) or {}
        runs = list(raw.get("runs") or [])
        for i, run in enumerate(runs):
            if run.get("cloud_run_id") == cloud_run_id:
                runs[i] = {**run, **changes}
                break
        store.update_schedule(schedule_id, runs=runs[-30:])

    def _pull_scheduled_project(s: _sched.Schedule) -> None:
        remote, token = _schedule_repo(s)
        if not (remote and token):
            return
        try:
            from app.git import sync as _gs
            result = _gs.pull_detailed(store.project_dir(s.project_id), remote, token)
            if result.ok and hasattr(store, "bump_files_revision"):
                store.bump_files_revision(s.project_id, "cloud_schedule_pull")
        except Exception as exc:  # noqa: BLE001
            log.warning("cloud schedule pull failed schedule=%s: %s", s.id, exc)

    def _mirror_cloud_run(s: _sched.Schedule, run: dict, task_id: str) -> None:
        session_id = run.get("session_id") or ""
        key = session_id or run.get("id", "")
        if not key:
            return
        with _cloud_schedule_lock:
            if key in _cloud_schedule_mirrors:
                return
            _cloud_schedule_mirrors.add(key)
        try:
            adapter = _schedule_adapter(s)
            for event in adapter.stream_events(session_id):
                svc.record_run_event(task_id, event.kind, event.text, event.data)
                if event.kind == "step" and event.text:
                    svc.activity(task_id, event.text, process=True)
                elif event.kind == "done":
                    if event.text:
                        svc.activity(task_id, event.text, deliverable=True)
                    if store.get_task(task_id).status == TaskStatus.RUNNING:
                        svc.to_review(task_id)
                    _pull_scheduled_project(s)
                    _update_cloud_run(s.id, run["id"], status="review")
                    _persist_schedule_projection(s, "operra: record cloud schedule run")
                    break
                elif event.kind == "action_required":
                    if store.get_task(task_id).status == TaskStatus.RUNNING:
                        svc.request_input(task_id, event.text or "云端计划需要你确认后才能继续")
                    _update_cloud_run(s.id, run["id"], status="needs_input")
                    _persist_schedule_projection(s, "operra: record cloud schedule checkpoint")
                    break
                elif event.kind == "error":
                    if store.get_task(task_id).status == TaskStatus.RUNNING:
                        svc.fail(task_id, event.text or "QCA 云端计划运行失败")
                    _update_cloud_run(s.id, run["id"], status="failed", note=event.text)
                    _persist_schedule_projection(s, "operra: record failed cloud schedule run")
                    break
        except Exception as exc:  # noqa: BLE001
            log.warning("cloud schedule log mirror failed schedule=%s run=%s: %s", s.id, run.get("id"), exc)
            store.update_schedule(s.id, sync_error=str(exc))
        finally:
            with _cloud_schedule_lock:
                _cloud_schedule_mirrors.discard(key)

    def _adopt_cloud_run(s: _sched.Schedule, run: dict) -> str:
        raw = store.get_schedule(s.id) or {}
        runs = list(raw.get("runs") or [])
        existing = next((x for x in runs if x.get("cloud_run_id") == run.get("id")), None)
        task_id = (existing or {}).get("task_id", "")
        task = store.get_task(task_id) if task_id else None
        if task is None:
            goal = Scheduler._maintenance_goal(s) if s.target_artifact else s.goal
            task = svc.create_task(WS_DEFAULT, goal, project_id=s.project_id,
                                   schedule_id=s.id, qca_model=s.qca_model or None)
            svc.submit(task.id)
            svc.mark_running(task.id, CLOUD_QCA, run.get("session_id") or run.get("id", ""))
            task_id = task.id
            entry = {"fired_at": run.get("created_at", ""), "task_id": task_id,
                     "status": "running", "cloud_run_id": run.get("id", ""),
                     "session_id": run.get("session_id", ""),
                     "trigger": (run.get("trigger_context") or {}).get("type", "schedule")}
            if existing:
                runs[runs.index(existing)] = {**existing, **entry}
            else:
                runs.append(entry)
            store.update_schedule(s.id, runs=runs[-30:], last_task_id=task_id,
                                  last_run=run.get("created_at", ""))
        if run.get("error") and store.get_task(task_id).status == TaskStatus.RUNNING:
            svc.fail(task_id, str(run["error"]))
            _update_cloud_run(s.id, run["id"], status="failed", note=str(run["error"]))
        elif (existing or {}).get("status") not in ("review", "failed", "needs_input"):
            threading.Thread(target=_mirror_cloud_run, args=(s, run, task_id), daemon=True,
                             name=f"schedule-run-{run.get('id', '')}").start()
        return task_id

    def _sync_cloud_schedule(raw: dict) -> None:
        s = _sched.Schedule.from_dict(raw)
        if s.provider != _sched.QCA_DEPLOYMENT or not s.deployment_id:
            return
        try:
            adapter = _schedule_adapter(s)
            dep = adapter.get_deployment(s.deployment_id)
            # 每次读最近 100 条，而不是只依赖时间水位：若 Operra 在 run 仍执行时退出，
            # 重启后仍能重新订阅该 Session；已完成项由 cloud_run_id 幂等跳过。
            page = adapter.list_deployment_runs(s.deployment_id, limit=100)
            # API newest-first；本地按时间正序追加，历史更容易阅读。
            for run in reversed(page.get("data") or []):
                _adopt_cloud_run(s, run)
            current = store.get_schedule(s.id) or raw
            projection = _deployment_projection(dep)
            changes = {key: value for key, value in projection.items()
                       if current.get(key) != value}
            adopted_changed = any(current.get(key) != raw.get(key)
                                  for key in ("runs", "last_task_id", "last_run"))
            # 这是“最后一次观察到物质变化”，不是 poll 心跳；否则 tracked 文件会每 30 秒变脏。
            if changes or adopted_changed:
                from datetime import datetime as _dt, timezone as _tz
                updated = store.update_schedule(s.id, **changes,
                                                last_cloud_sync=_dt.now(_tz.utc).isoformat())
                _persist_schedule_projection(_sched.Schedule.from_dict(updated),
                                             "operra: reconcile cloud schedule")
        except Exception as exc:  # noqa: BLE001
            log.warning("cloud schedule sync failed schedule=%s: %s", s.id, exc)
            current = store.get_schedule(s.id) or {}
            if current.get("sync_error") != str(exc):
                store.update_schedule(s.id, sync_error=str(exc))

    def _sync_cloud_schedule_bg(raw: dict) -> None:
        schedule_id = raw.get("id", "")
        if not schedule_id:
            return
        with _cloud_schedule_lock:
            if schedule_id in _cloud_schedule_syncing:
                return
            _cloud_schedule_syncing.add(schedule_id)

        def _run():
            try:
                _sync_cloud_schedule(raw)
            finally:
                with _cloud_schedule_lock:
                    _cloud_schedule_syncing.discard(schedule_id)

        threading.Thread(target=_run, daemon=True, name=f"schedule-sync-{schedule_id}").start()

    def _migrate_legacy_schedule_bg(raw: dict) -> None:
        """把历史本地计划原位迁成 QCA Deployment；失败保留原记录并稍后重试。"""
        schedule_id = raw.get("id", "")
        if not schedule_id or _schedule_provider() == _sched.LOCAL_LEGACY:
            return
        with _cloud_schedule_lock:
            if schedule_id in _cloud_schedule_syncing:
                return
            _cloud_schedule_syncing.add(schedule_id)

        def _run():
            dep = None
            try:
                s = _sched.Schedule.from_dict(raw)
                remote, token = _schedule_repo(s)
                if not (remote and token and config.qca_connected(WS_DEFAULT)):
                    raise RuntimeError("历史计划等待 QCA 与 GitHub 授权后迁移到云端")
                adapter = _schedule_adapter(s)
                dep = adapter.create_deployment(_deployment_body(s, adapter, remote, token))
                updated = store.update_schedule(s.id, provider=_sched.QCA_DEPLOYMENT,
                                                **_deployment_projection(dep))
                migrated = _sched.Schedule.from_dict(updated)
                sync_ok, sync_message = _push_schedule_state(migrated, "operra: migrate schedule to QCA")
                if not sync_ok:
                    raise RuntimeError(sync_message or "项目仓库同步失败")
            except Exception as exc:  # noqa: BLE001
                log.warning("legacy schedule migration deferred schedule=%s: %s", schedule_id, exc)
                if dep and dep.get("id"):
                    try:
                        _schedule_adapter(_sched.Schedule.from_dict(raw)).archive_deployment(dep["id"])
                    except Exception:  # noqa: BLE001
                        pass
                    store.update_schedule(schedule_id, provider=_sched.LOCAL_LEGACY,
                                          deployment_id="", cloud_status="")
                store.update_schedule(schedule_id, sync_error=str(exc))
            finally:
                with _cloud_schedule_lock:
                    _cloud_schedule_syncing.discard(schedule_id)

        threading.Thread(target=_run, daemon=True, name=f"schedule-migrate-{schedule_id}").start()

    # —— 云端Oopz 的工具 registry（进程内执行，打本地状态；ADR-027 最小能力集）——
    def _find_project_by_name(name):
        name = (name or "").strip()
        for p in store.list_projects(WS_DEFAULT):
            if name and (name in p.name or p.name in name):
                return p
        return None

    def _xiaoO_registry():
        def _list_projects(a):
            return [s.to_dict() for s in projects.list_status(WS_DEFAULT)]

        def _list_tasks(a):
            proj = _find_project_by_name(a.get("project")) if a.get("project") else None
            tasks = store.tasks_of_project(proj.id) if proj else store.list_tasks(WS_DEFAULT)
            return [_task_brief(t) for t in tasks]

        def _get_task(a):
            ref = (a.get("task") or "").strip()
            t = _find_task(ref)
            if not t:
                return {"error": "没找到任务：" + ref}
            return _task_snapshot(store, t)

        def _create_project(a):
            # ADR-116：项目必须绑仓库（仓库=项目大脑）——没给 remote 就默认自动建；
            # 连 PAT 都没有 → 不建项目（先校验再创建，不留孤儿/裸项目）。
            remote = (a.get("remote") or "").strip()
            created_remote = False
            if not remote:
                pat = config.get_effective_github_token(WS_DEFAULT)
                if not pat:
                    return {"error": "项目需要一个 GitHub 仓库来存放一切产出。请老板先在「设置 → 代码仓库」连接 GitHub"
                                     "（或直接给我一个仓库地址），然后再建项目。"}
                try:
                    from app.git import github
                    info = github.create_repo(pat, _repo_slug(a.get("repo_name") or a["name"]),
                                              a.get("goal", ""), private=True)
                    remote = info["clone_url"]
                    created_remote = True
                except Exception as e:  # noqa: BLE001
                    from app.git.github import humanize_github_error
                    return {"error": humanize_github_error(str(e))}
            else:
                token = config.get_effective_github_token(WS_DEFAULT)
                if remote.startswith(("http://", "https://")) and not token:
                    return {"error": "链接 GitHub 仓库前请先在设置中连接 GitHub。"}
                try:
                    from app.git import sync
                    sync.remote_has_commits(remote, token)
                except Exception as e:  # noqa: BLE001
                    from app.git.sync import humanize_git_error
                    return {"error": humanize_git_error(str(e))}
            p = projects.create_project(WS_DEFAULT, a["name"], a.get("goal", ""))
            try:
                _adopt_remote(p.id, remote, WS_DEFAULT)
                store.set_project_git(p.id, remote=remote)
            except Exception as e:  # noqa: BLE001
                store.purge_project(p.id) if hasattr(store, "purge_project") else store.delete_project(p.id)
                from app.git.sync import humanize_git_error
                note = humanize_git_error(str(e))
                if created_remote:
                    note += " GitHub 空仓库已经创建，可稍后用同一地址重新链接。"
                return {"error": note}
            return {"id": p.id, "name": p.name, "remote": remote}

        def _create_task(a):
            proj = _find_project_by_name(a["project"])
            if not proj:
                return {"error": "项目不存在：" + a["project"]}
            qca_model = None
            pat = config.get_effective_qca_pat(WS_DEFAULT)
            raw_model = (a.get("qca_model") or "").strip()
            if pat:
                from app.engine.qca_provision import pick_task_model
                try:
                    qca_model = pick_task_model(pat, model=raw_model or None)
                except ValueError as e:
                    return {"error": str(e)}
            elif raw_model:
                return {"error": "指定 model 需先在设置中配置 QCA 运行 Token"}
            t = svc.create_task(WS_DEFAULT, a["goal"], project_id=proj.id, qca_model=qca_model)
            svc.submit(t.id)
            _dispatch_bg(t.id)   # 派给 QCA 任务会话（用途A）
            out = {"id": t.id, "title": store.get_task(t.id).title, "project": proj.name, "status": "queued"}
            if qca_model:
                out["qca_model"] = qca_model
            return out

        def _list_qca_models(a):
            """供 Oopz 确认建任务前查可用 model（与项目页「新建任务」同源）。"""
            pat = config.get_effective_qca_pat(WS_DEFAULT)
            if not pat:
                return {"models": [], "default": "", "error": "未配置 QCA 运行 Token"}
            from app.engine.qca_provision import DEFAULT_MODEL, list_enabled_models, resolve_enabled_model
            try:
                from app.engine import qca_provision as qp
                raw = qp._req("GET", "/models", pat)  # noqa: SLF001
                items = (raw.get("data") if isinstance(raw, dict) else raw) or []
                models = [{"id": m["id"], "display_name": m.get("display_name") or m["id"]}
                          for m in items if m.get("is_enabled") and m.get("id")]
                return {"models": models, "default": resolve_enabled_model(pat)}
            except Exception as e:  # noqa: BLE001
                enabled = list_enabled_models(pat)
                return {"models": [{"id": m, "display_name": m} for m in enabled],
                        "default": resolve_enabled_model(pat) if enabled else DEFAULT_MODEL}

        def _find_task(ref):
            ref = (ref or "").strip()
            for t in store.list_tasks(WS_DEFAULT):
                if ref and (ref == t.id or ref in t.title or t.title in ref):
                    return t
            return None

        def _cancel_task(a):
            t = _find_task(a.get("task"))
            if not t:
                return {"error": "没找到任务：" + str(a.get("task"))}
            try:
                svc.cancel(t.id)
                return {"cancelled": True, "title": t.title}
            except Exception as e:  # noqa: BLE001
                return {"error": "无法取消（" + str(e) + "）"}

        def _revise_task(a):
            """显式代投（ADR-118 R2）：确认后把施工指令交给任务执行对话，不在 Oopz 线程续聊。"""
            t = _find_task(a.get("task"))
            if not t:
                return {"error": "没找到任务：" + str(a.get("task"))}
            fb = (a.get("feedback") or "").strip()
            if not fb:
                return {"error": "转交内容不能为空"}
            via = "oopz_handoff"
            note = ""
            if t.status == TaskStatus.REVIEW:
                svc.revise(t.id, fb, via=via); _dispatch_bg(t.id)
                note = "已转给任务执行对话，按反馈继续。"
            elif t.status == TaskStatus.NEEDS_INPUT:
                svc.provide_input(t.id, fb, via=via); _dispatch_bg(t.id)
                note = "已转给任务执行对话，继续执行。"
            elif t.status in (TaskStatus.RUNNING, TaskStatus.QUEUED, TaskStatus.TRIAGE):
                store.append_event(t.id, EventType.INPUT_PROVIDED,
                                   {"answer": fb, "kind": "followup", "via": via})
                note = "已转给任务执行对话，本轮完成后接着做。"
            elif t.status in TERMINAL:
                svc.reopen(t.id, fb, via=via); _dispatch_bg(t.id)
                note = "已转给任务执行对话，接着这个任务继续干。"
            else:
                return {"error": "任务当前状态（" + t.status.value + "）暂时无法转交"}
            return {"handoff": True, "ok": True, "task_id": t.id, "title": t.title, "note": note}

        def _get_settings(a):
            prof = config.get_assistant(WS_DEFAULT)
            result = {
                "github_connected": config.github_connected(WS_DEFAULT),
                "qca_connected": config.qca_connected(WS_DEFAULT),
                "lui_engine": config.get_lui_engine(WS_DEFAULT),
                "assistant_name": prof.name,
                "assistant_style": prof.style,
            }
            return result

        def _set_config(a):
            """改工作台配置（不含密钥；PAT 请老板去设置页）。"""
            changes = []
            if a.get("lui_engine"):
                mode = (a["lui_engine"] or "").strip().lower()
                if mode not in ("cloud", "rules"):
                    return {"error": "lui_engine 只能是 cloud / rules"}
                config.set_lui_engine(WS_DEFAULT, mode)
                changes.append("lui_engine=" + mode)
            name = (a.get("assistant_name") or "").strip()
            style = (a.get("assistant_style") or "").strip()
            if name or style:
                config.set_assistant(WS_DEFAULT, name=name or None, style=style or None)
                changes.append("assistant")
            if a.get("github_pat") or a.get("qca_pat"):
                return {"error": "密钥不能经对话设置，请老板到「设置」页连接 GitHub / 填写 QCA PAT。"}
            if not changes:
                return {"error": "没收到可改的配置项（lui_engine / assistant_name / assistant_style）"}
            return {"ok": True, "updated": changes, "settings": _get_settings({})}

        def _list_project_resources(a):
            """列某项目的连接器(MCP)与技能（不含凭证密钥）。"""
            proj = _find_project_by_name(a.get("project"))
            if not proj:
                return {"error": "项目不存在：" + str(a.get("project"))}
            kind = (a.get("kind") or "all").strip().lower()
            out = {"project": proj.name, "project_id": proj.id}
            if kind in ("all", "connectors", "connector", "mcp"):
                out["connectors"] = [_res_brief(r.masked())
                                     for r in resources.list(WS_DEFAULT, ResourceType.MCP, proj.id)]
            if kind in ("all", "skills", "skill"):
                skills = [_res_brief(r.masked())
                          for r in resources.list(WS_DEFAULT, ResourceType.SKILL, proj.id)]
                if hasattr(store, "list_skill_files"):
                    known = {s["name"] for s in skills}
                    for sf in store.list_skill_files(proj.id):
                        if sf["name"] in known:
                            continue
                        skills.append({"id": f"file:{proj.id}:{sf['name']}", "type": "skill",
                                       "name": sf["name"], "source": "file", "secret": False,
                                       "payload": {"instructions": sf.get("instructions", "")},
                                       "updated_at": "", "has_auth": False})
                out["skills"] = skills
            return out

        def _add_connector(a):
            """给项目添加或更新远程 MCP 连接器。"""
            proj = _find_project_by_name(a.get("project"))
            if not proj:
                return {"error": "项目不存在：" + str(a.get("project"))}
            name = (a.get("name") or "").strip()
            url = (a.get("url") or "").strip()
            if not name or not url:
                return {"error": "名称和 URL 都要填"}
            auth = (a.get("authorization") or a.get("auth") or "").strip()
            clear_auth = bool(a.get("clear_auth"))
            existing = resources.find(WS_DEFAULT, ResourceType.MCP, name, proj.id)
            if existing:
                merged = {**(existing.payload or {}), "url": url}
                if auth:
                    merged["headers"] = {"Authorization": auth}
                elif clear_auth:
                    merged.pop("headers", None)
                resources.update(existing.id, merged)
                r = resources.get(existing.id)
                return {"ok": True, "updated": True, "connector": _res_brief(r.masked())}
            payload = {"url": url}
            if auth:
                payload["headers"] = {"Authorization": auth}
            r = resources.add(WS_DEFAULT, ResourceType.MCP, name, payload, project_id=proj.id)
            return {"ok": True, "connector": _res_brief(r.masked())}

        def _remove_connector(a):
            proj = _find_project_by_name(a.get("project"))
            if not proj:
                return {"error": "项目不存在：" + str(a.get("project"))}
            name = (a.get("name") or "").strip()
            if not name:
                return {"error": "要删哪个连接器？给个名称"}
            existing = resources.find(WS_DEFAULT, ResourceType.MCP, name, proj.id)
            if not existing:
                return {"error": "没找到连接器：" + name}
            resources.delete(existing.id)
            return {"ok": True, "removed": name, "project": proj.name}

        def _add_skill(a):
            """给项目添加或更新内联技能（默认登记云端；与项目页「添加技能」同路径）。"""
            proj = _find_project_by_name(a.get("project"))
            if not proj:
                return {"error": "项目不存在：" + str(a.get("project"))}
            name = (a.get("name") or "").strip()
            instructions = (a.get("instructions") or a.get("content") or "").strip()
            if not name or not instructions:
                return {"error": "名称和内容都要填"}
            existing = resources.find(WS_DEFAULT, ResourceType.SKILL, name, proj.id)
            old_sid = (existing.payload or {}).get("skill_id") if existing else None
            skill_id = _register_skill_cloud(WS_DEFAULT, name, instructions, old_sid)
            payload = {"instructions": instructions}
            if skill_id:
                payload["skill_id"] = skill_id
                payload["qca_type"] = "custom"
            if existing:
                resources.update(existing.id, payload)
                r = resources.get(existing.id)
            else:
                r = resources.add(WS_DEFAULT, ResourceType.SKILL, name, payload,
                                  secret=False, project_id=proj.id)
            _sync_skill_file(r)
            return {"ok": True, "skill": _res_brief(r.masked()), "skill_id": skill_id}

        def _remove_skill(a):
            proj = _find_project_by_name(a.get("project"))
            if not proj:
                return {"error": "项目不存在：" + str(a.get("project"))}
            name = (a.get("name") or "").strip()
            if not name:
                return {"error": "要删哪个技能？给个名称"}
            existing = resources.find(WS_DEFAULT, ResourceType.SKILL, name, proj.id)
            if not existing:
                if hasattr(store, "delete_skill_file") and store.delete_skill_file(proj.id, name):
                    return {"ok": True, "removed": name, "project": proj.name, "source": "file"}
                return {"error": "没找到技能：" + name}
            sid = (existing.payload or {}).get("skill_id")
            if sid and config.qca_connected(WS_DEFAULT):
                try:
                    dispatcher.registry.get().delete_skill(sid)
                except Exception:  # noqa: BLE001
                    pass
            if hasattr(store, "delete_skill_file"):
                store.delete_skill_file(proj.id, name)
            resources.delete(existing.id)
            return {"ok": True, "removed": name, "project": proj.name}

        return {
            "list_projects": {"description": "列出所有项目及其任务计数 / 未结数",
                              "schema": {"type": "object", "properties": {}}, "fn": _list_projects},
            "list_tasks": {"description": "列出任务（可选 project 项目名过滤）",
                           "schema": {"type": "object", "properties": {"project": {"type": "string"}}}, "fn": _list_tasks},
            "get_task": {"description": "任务快照（状态+一句进展+是否未读）。只用于简报/指路，禁止长段复读 activity；详情让用户打开任务页。",
                         "schema": {"type": "object", "properties": {"task": {"type": "string"}}, "required": ["task"]}, "fn": _get_task},
            "create_project": {"description": "建一个项目（必绑仓库：remote=链接已有，否则自动建私有仓）。"
                                              "repo_name 必须是**简洁的英文小写连字符仓库名**（如 market-research），由你根据项目内容起。花钱+对外，先确认。",
                               "schema": {"type": "object", "properties": {"name": {"type": "string"}, "goal": {"type": "string"},
                                          "repo_name": {"type": "string", "description": "英文仓库名，小写连字符"},
                                          "remote": {"type": "string"}}, "required": ["name", "repo_name"]}, "fn": _create_project},
            "create_task": {"description": "在某项目下建任务并派给 QCA 云端执行。花钱+写用户仓库，先确认。"
                            "可选 qca_model（如 lite/efficient/ultimate；创建后不可改；空=账号默认）。"
                            "不确定可用 model 时先调 list_qca_models。",
                            "schema": {"type": "object",
                                       "properties": {"project": {"type": "string"}, "goal": {"type": "string"},
                                                      "qca_model": {"type": "string",
                                                                    "description": "QCA model id，如 lite、ultimate；留空用默认"}},
                                       "required": ["project", "goal"]}, "fn": _create_task},
            "list_qca_models": {"description": "列出当前 PAT 下可用的 QCA 执行模型（建任务前选型）",
                              "schema": {"type": "object", "properties": {}}, "fn": _list_qca_models},
            "cancel_task": {"description": "取消/放弃一个任务（会停掉云端在跑的活）。难撤销，先确认。",
                            "schema": {"type": "object", "properties": {"task": {"type": "string"}}, "required": ["task"]}, "fn": _cancel_task},
            "revise_task": {"description": "显式代投：把施工级指令转交给任务执行对话（=任务页那条会话）。"
                                              "必须先确认；转交后不在 Oopz 里继续讨论实现细节；后续回复在任务页。",
                            "schema": {"type": "object", "properties": {"task": {"type": "string"}, "feedback": {"type": "string"}},
                                       "required": ["task", "feedback"]}, "fn": _revise_task},
            "get_settings": {"description": "读取工作台配置（连接状态、Oopz 模式、助手名/风格；不含密钥）",
                             "schema": {"type": "object", "properties": {}}, "fn": _get_settings},
            "set_config": {"description": "改工作台配置：lui_engine(cloud|rules)、"
                                           "assistant_name、assistant_style。密钥请引导去设置页。",
                           "schema": {"type": "object",
                                      "properties": {"lui_engine": {"type": "string"},
                                                     "assistant_name": {"type": "string"},
                                                     "assistant_style": {"type": "string"}}},
                           "fn": _set_config},
            "list_project_resources": {"description": "列出某项目的连接器(MCP)和技能（不含凭证密钥）",
                                       "schema": {"type": "object",
                                                  "properties": {"project": {"type": "string"},
                                                                 "kind": {"type": "string",
                                                                          "description": "all|connectors|skills"}},
                                                  "required": ["project"]},
                                       "fn": _list_project_resources},
            "add_connector": {"description": "给项目添加或更新远程 MCP 连接器（name+url；authorization 可选留空）。"
                                             "同名即更新 URL/鉴权。zip 技能包不走此工具。",
                              "schema": {"type": "object",
                                         "properties": {"project": {"type": "string"}, "name": {"type": "string"},
                                                        "url": {"type": "string"},
                                                        "authorization": {"type": "string",
                                                                            "description": "Authorization 头，如 Bearer xxx；留空=无鉴权"},
                                                        "clear_auth": {"type": "boolean",
                                                                       "description": "更新时显式清除鉴权头"}},
                                         "required": ["project", "name", "url"]},
                              "fn": _add_connector},
            "remove_connector": {"description": "删除项目的 MCP 连接器（按名称）。难撤销，先确认。",
                                 "schema": {"type": "object",
                                            "properties": {"project": {"type": "string"}, "name": {"type": "string"}},
                                            "required": ["project", "name"]},
                                 "fn": _remove_connector},
            "add_skill": {"description": "给项目添加或更新内联技能（instructions=做事方法；默认登记云端）。"
                                         "同名即更新。zip 技能包请引导老板去项目页上传。",
                          "schema": {"type": "object",
                                     "properties": {"project": {"type": "string"}, "name": {"type": "string"},
                                                    "instructions": {"type": "string"}},
                                     "required": ["project", "name", "instructions"]},
                          "fn": _add_skill},
            "remove_skill": {"description": "删除项目的技能（按名称）。难撤销，先确认。",
                             "schema": {"type": "object",
                                        "properties": {"project": {"type": "string"}, "name": {"type": "string"}},
                                        "required": ["project", "name"]},
                             "fn": _remove_skill},
        }

    _pat_provider = lambda: config.get_effective_qca_pat(WS_DEFAULT)  # noqa: E731

    def _oopz_env_provider() -> str:
        """Oopz 专用 QCA 沙箱（operra-oopz-env），与任务运行时 operra-rt-env 分离。"""
        cached = config.get_oopz_env_id(WS_DEFAULT) or os.environ.get("QCA_OOPZ_ENV_ID", "")
        if cached:
            return cached
        pat = _pat_provider()
        if not pat:
            return ""
        from app.engine.qca_provision import ensure_oopz_env
        eid = ensure_oopz_env(pat)
        config.set_oopz_env_id(WS_DEFAULT, eid)
        return eid

    _oopz_reg: dict = {}

    def _capability_snapshot(workspace_id: str = WS_DEFAULT) -> dict:
        return build_capability_snapshot(
            tool_names=_oopz_reg.keys(),
            qca_connected=config.qca_connected(workspace_id),
            github_connected=config.github_connected(workspace_id),
            lui_engine=_lui_mode,
        )

    clarifier = None
    if _lui_mode == "cloud":
        # 始终构造：PAT 动态读配置/env；Oopz 用独立 agent+env，不跟任务运行时混用
        from app.operator.cloud_xiaoO import CloudXiaoO
        from app.operator.clarifier import Clarifier
        _oopz_reg.update(_xiaoO_registry())
        _oopz_reg["get_capabilities"] = {
            "description": "读取 Operra 当前真实能力、连接状态与已废弃/暂缓边界。回答能否做或怎么配置前必须调用。",
            "schema": {"type": "object", "properties": {}},
            "fn": lambda _a: _capability_snapshot(WS_DEFAULT),
        }
        _oopz_reg["get_product_knowledge"] = {
            "description": "读取 Operra 产品知识库。回答 Operra 是什么、为什么这样设计、怎么使用、概念与产品边界时必须先调用；用人话回答，不向普通用户堆技术术语。",
            "schema": {"type": "object", "properties": {}},
            "fn": lambda _a: {
                "content": _PRODUCT_KNOWLEDGE_DOC.read_text(encoding="utf-8"),
                "source": "docs/09-how-operra-works.md",
            },
        }
        lui_agent = CloudXiaoO(root, _pat_provider, registry=_oopz_reg,
                               profile=config.get_assistant(WS_DEFAULT),
                               env_provider=_oopz_env_provider,
                               capability_provider=_capability_snapshot)
        clarifier = Clarifier(_pat_provider, lambda: os.environ.get("QCA_ENV_ID") or _oopz_env_provider())

    _startup_hooks: list = []

    def _on_startup(fn):
        _startup_hooks.append(fn)

    from app.services.feedback_outbox import FeedbackOutbox
    feedback_outbox = FeedbackOutbox(_feedback_dir())

    def _feedback_sender(bundle: dict) -> bool:
        repo = os.environ.get("OPERRA_FEEDBACK_REPO", "").strip() or _DEFAULT_FEEDBACK_REPO
        url = os.environ.get("OPERRA_FEEDBACK_URL", "").strip()
        pat = config.get_effective_github_token(WS_DEFAULT)
        forwarded = _forward_feedback_issue(repo, bundle, pat) if repo and pat else bool(url and _forward_feedback(url, bundle))
        log.info("feedback id=%s kind=%s forwarded=%s len=%d", bundle.get("id"), bundle.get("kind"),
                 forwarded, len(bundle.get("text", "")))
        return forwarded

    def _feedback_delivery_available(workspace_id: str = WS_DEFAULT) -> bool:
        repo = os.environ.get("OPERRA_FEEDBACK_REPO", "").strip() or _DEFAULT_FEEDBACK_REPO
        return bool(
            (repo and config.get_effective_github_token(workspace_id))
            or os.environ.get("OPERRA_FEEDBACK_URL", "").strip()
        )

    def _flush_pending_feedback() -> None:
        if _feedback_delivery_available():
            result = feedback_outbox.retry_due(_feedback_sender)
            if result["attempted"]:
                log.info("feedback post-connect attempted=%d delivered=%d",
                         result["attempted"], result["delivered"])

    from app.services.github_oauth_monitor import GitHubOAuthMonitor
    github_oauth_monitor = GitHubOAuthMonitor(
        config, os.environ.get("OPERRA_GITHUB_CLIENT_ID", ""), enabled=not _is_memory,
        on_connected=_flush_pending_feedback)
    _on_startup(lambda: github_oauth_monitor.start(WS_DEFAULT))

    if os.environ.get("OPERRA_FEEDBACK_RETRY", "1") != "0":
        def _start_feedback_retry():
            interval = max(30, int(os.environ.get("OPERRA_FEEDBACK_RETRY_SECONDS", "300")))
            # 显式目录用于测试/隔离环境，不得把真实 legacy 数据带入该环境。
            adopted = (feedback_outbox.adopt_legacy(_DATA / "feedback")
                       if not os.environ.get("OPERRA_FEEDBACK_DIR") and _is_legacy_migration_target(root)
                       else 0)
            if adopted:
                log.info("feedback outbox adopted %d legacy item(s)", adopted)
            retention_days = max(0, int(os.environ.get("OPERRA_FEEDBACK_RETENTION_DAYS", "30")))
            purged = feedback_outbox.purge_delivered(retention_days)
            if purged:
                log.info("feedback outbox purged %d delivered item(s) older than %d day(s)",
                         purged, retention_days)

            def _loop():
                while True:
                    try:
                        if _feedback_delivery_available():
                            result = feedback_outbox.retry_due(_feedback_sender)
                            if result["attempted"]:
                                log.info("feedback retry attempted=%d delivered=%d",
                                         result["attempted"], result["delivered"])
                    except Exception:  # noqa: BLE001
                        log.exception("feedback retry loop failed")
                    time.sleep(interval)

            threading.Thread(target=_loop, daemon=True, name="feedback-outbox").start()

        _on_startup(_start_feedback_retry)

    # 云端计划：QCA 是唯一生产时钟。本线程只拉 Deployment Runs / Session Events 到本地投影；
    # local_legacy 的 tick 仅兼容迁移前数据和测试，不负责新建的生产计划。
    if os.environ.get("OPERRA_SCHEDULER", "1") != "0":
        def _start_scheduler():
            from datetime import datetime as _dt

            def _loop():
                while True:
                    try:
                        if _schedule_provider() == _sched.LOCAL_LEGACY:
                            scheduler.tick(_dt.now())
                        for raw in store.all_schedules():
                            if raw.get("provider") == _sched.QCA_DEPLOYMENT:
                                _sync_cloud_schedule_bg(raw)
                            elif _schedule_provider() != _sched.LOCAL_LEGACY:
                                _migrate_legacy_schedule_bg(raw)
                    except Exception:  # noqa: BLE001
                        pass
                    time.sleep(60.0)

            threading.Thread(target=_loop, daemon=True).start()

        _on_startup(_start_scheduler)

    # 大脑保养（file-system-base §6）：每天检查一次，JOURNAL 按月归档、MEMORY 过长压实
    if os.environ.get("OPERRA_BRAIN_MAINT", "1") != "0" and hasattr(store, "maintain_brain"):
        def _start_brain_maintenance():
            import json as _json
            from datetime import datetime as _dt, timezone as _tz

            marker = Path(root) / ".operra" / "brain_maintenance.json"
            interval_h = float(os.environ.get("OPERRA_BRAIN_MAINT_HOURS", "24"))

            def _due() -> bool:
                try:
                    if marker.exists():
                        data = _json.loads(marker.read_text(encoding="utf-8"))
                        last = _dt.fromisoformat(data.get("last_run", ""))
                        if last.tzinfo is None:
                            last = last.replace(tzinfo=_tz.utc)
                        elapsed = (_dt.now(_tz.utc) - last).total_seconds() / 3600
                        return elapsed >= interval_h
                except Exception:  # noqa: BLE001
                    pass
                return True

            def _run():
                touched = 0
                for p in store.list_projects():
                    if getattr(p, "system", False):
                        continue
                    try:
                        r = store.maintain_brain(p.id)
                        if r.get("journal") or r.get("memory"):
                            touched += 1
                    except Exception:  # noqa: BLE001
                        pass
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text(_json.dumps({"last_run": _dt.now(_tz.utc).isoformat(), "projects": touched}),
                                  encoding="utf-8")

            def _loop():
                while True:
                    try:
                        if _due():
                            _run()
                    except Exception:  # noqa: BLE001
                        pass
                    time.sleep(3600.0)   # 每小时看一次是否到点

            threading.Thread(target=_loop, daemon=True).start()

        _on_startup(_start_brain_maintenance)

    # 启动对账：后台线程随进程退出，但云端 QCA Session 仍会继续。用持久化 session id +
    # after_id 重新订阅原事件流；绝不重发 goal。只有无法识别的本地遗留 Run 才按旧语义收口。
    if os.environ.get("OPERRA_RECONCILE", "1") != "0":
        def _reconcile_running():
            def _go():
                time.sleep(2.0)   # 等服务起来再对账
                targets = _reconcile_targets(store.list_tasks(WS_DEFAULT))
                if targets:
                    log.warning("reconcile: %d orphan running task(s): %s", len(targets), targets)
                for tid in targets:
                    try:
                        cursor = store.get_run_cursor(tid) if hasattr(store, "get_run_cursor") else {}
                        info = _reconnect_info(store.get_events(tid), cursor)
                        if info:
                            for delay in (0, 5, 20):
                                if delay:
                                    time.sleep(delay)
                                status = dispatcher.reconnect_task(
                                    tid, info["run_id"], after_id=info.get("after_id"),
                                    completed_text=(info.get("completed_text")
                                                    if info.get("completed") else None),
                                )
                                if status != TaskStatus.RUNNING.value:
                                    break
                            continue
                        # 非 QCA/缺少 session id 的历史遗留任务无法远程重连，保留旧的安全收口。
                        svc.activity(tid, "上次本地执行随服务重启而停止，已收口为待验收。"
                                          "如需继续，可在右侧追加指令。")
                        svc.to_review(tid)
                        log.info("reconcile legacy: task=%s -> review", tid)
                    except Exception:  # noqa: BLE001
                        log.exception("reconcile FAILED task=%s", tid)

            threading.Thread(target=_go, daemon=True).start()

        _on_startup(_reconcile_running)

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        for fn in _startup_hooks:
            fn()
        yield

    app = FastAPI(title="Operra API", version=current_version(), lifespan=_lifespan)
    app.state.oopz_registry = _oopz_reg
    app.state.capability_snapshot = _capability_snapshot
    app.include_router(build_project_evidence_router(store))
    app.include_router(build_update_router(root))

    @app.get("/")
    def index():
        return FileResponse(_STATIC / "index.html")

    @app.get("/api/capabilities")
    def capabilities(workspace_id: str = WS_DEFAULT):
        """只读实时能力快照；不接触、不返回任何密钥值。"""
        return _capability_snapshot(workspace_id)

    @app.post("/api/message")
    def message(body: MessageIn):
        if lui_agent is not None:   # 真 agent LUI：Oopz 用工具操作工作台，返回自由文本
            try:
                if hasattr(lui_agent, "handle_result"):
                    result = lui_agent.handle_result(body.workspace_id, body.text, lang=body.lang,
                                                     conversation_id=body.conversation_id)
                    return {"reply": result.get("reply", ""), "recovery": result.get("recovery"),
                            "action": "agent", "task_id": None, "data": None}
                return {"reply": lui_agent.handle(body.workspace_id, body.text), "action": "agent",
                        "task_id": None, "data": None, "recovery": None}
            except Exception as e:  # noqa: BLE001
                log.exception("Oopz non-stream request failed")
                ev = recovery_event(e, lang=body.lang)
                return {"reply": ev["text"], "recovery": ev["recovery"],
                        "action": "agent", "task_id": None, "data": None}
        r = operator.handle(body.workspace_id, body.text, source=body.source)
        return {"reply": r.reply, "action": r.action, "task_id": r.task_id, "data": r.data}

    @app.post("/api/message/stream")
    def message_stream(body: MessageIn):
        """Oopz 浮窗的流式回复：SSE 逐段推（工具活动 status / 增量 partial / 完整 message / 收尾 final）。
        云端 Oopz 走 handle_stream；规则版 Operator 直接给 final。
        前端拿不到流时回退老 /api/message。"""
        def _sse(ev: dict) -> str:
            return "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"

        def gen():
            try:
                if lui_agent is not None and hasattr(lui_agent, "handle_stream"):
                    for ev in lui_agent.handle_stream(body.workspace_id, body.text, lang=body.lang,
                                                      conversation_id=body.conversation_id):
                        yield _sse(ev)
                elif lui_agent is not None:                       # 无流式能力 → 一次性
                    yield _sse({"type": "final", "text": lui_agent.handle(body.workspace_id, body.text)})
                else:                                             # 规则版 Operator（即时）
                    r = operator.handle(body.workspace_id, body.text, source=body.source)
                    yield _sse({"type": "final", "text": r.reply, "action": r.action, "task_id": r.task_id})
            except Exception as e:                                # noqa: BLE001
                log.exception("Oopz stream failed")
                yield _sse(recovery_event(e, lang=body.lang))
            yield _sse({"type": "done"})

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/tasks")
    def list_tasks(workspace_id: str = WS_DEFAULT):
        tasks = store.list_tasks(workspace_id)
        return [_task_brief(t) for t in tasks]

    @app.get("/api/tasks/{task_id}")
    def task_detail(task_id: str):
        t = store.get_task(task_id)
        if not t:
            return JSONResponse({"error": "not_found"}, status_code=404)
        events = store.get_events(task_id)
        activities = [{"text": e.payload["text"], "ts": e.ts, "seq": e.seq}
                      for e in events if e.type == EventType.ACTIVITY]
        artifacts = [{"kind": e.payload.get("kind"), "name": e.payload.get("name"),
                      "ref": e.payload.get("ref"), "preview": e.payload.get("preview"),
                      "url": e.payload.get("url")}
                     for e in events if e.type == EventType.ARTIFACT]
        # 两层呈现（ADR-004）：人话 Activity（上）+ 原始 Trace（下，按需下钻）
        trace = [{"kind": e.payload.get("kind"), "text": e.payload.get("text", ""),
                  "data": e.payload.get("data", {}), "ts": e.ts}
                 for e in events if e.type == EventType.RUN_EVENT]
        fail_reason = next((e.payload.get("reason", "") for e in reversed(events)
                            if e.type == EventType.FAILED), "")
        interrupted = any(
            e.type == EventType.ACTIVITY and "被中断" in (e.payload.get("text") or "")
            for e in events
        )
        # 统一会话流：把 Oopz 的人话进展(ACTIVITY) + 用户追加的指令(INPUT_PROVIDED) 按时间顺序合成
        # 一条对话（任务页整页对话用；能带上双方、且随事件溯源持久化、刷新不丢）。
        convo = []
        for e in events:
            if e.type == EventType.ACTIVITY and e.payload.get("text"):
                p = e.payload
                txt = p["text"]
                # 过程叙述只供实时 SSE 折叠；刷新后的会话只保留正式交付
                if p.get("process") and not p.get("deliverable"):
                    continue
                if not p.get("deliverable"):
                    from app.engine.resilience import is_corrupt_output, is_process_narration
                    if is_corrupt_output(txt) or is_process_narration(txt):
                        continue
                # 历史兼容：旧 ACTIVITY 可能把过程独白和正式结论聚合在同一条消息里。
                # 读取时只投影用户可见正文，原始事件/Trace 不改写、仍可审计。
                from app.engine.resilience import project_deliverable
                projection = project_deliverable(txt)
                if projection.cleaned:
                    txt = projection.text
                    if not txt:
                        continue
                from app.services.learning_proposals import strip_learning_section
                txt = strip_learning_section(txt)
                if not txt:
                    continue
                convo.append({"role": "bot", "text": txt, "ts": e.ts, "seq": e.seq,
                              "process": bool(p.get("process")), "deliverable": bool(p.get("deliverable")),
                              "cleaned": projection.cleaned})
            elif e.type == EventType.INPUT_PROVIDED and e.payload.get("answer"):
                convo.append({"role": "user", "text": e.payload["answer"], "ts": e.ts, "seq": e.seq})
            elif e.type == EventType.INPUT_REQUESTED and e.payload.get("question"):
                # HITL 卡点问题也进对话（UX-1）：刷新后用户仍能看到「在等你回应什么」
                opts = e.payload.get("options") or []
                txt = e.payload["question"] + (("\n" + "\n".join(f"· {o}" for o in opts)) if opts else "")
                convo.append({"role": "bot", "text": txt, "ts": e.ts, "seq": e.seq, "ask": True})
        return {**_task_brief(t), "goal": t.goal, "fail_reason": fail_reason,
                "interrupted": interrupted,
                "qca_model": getattr(t, "qca_model", None) or "",
                "activities": activities, "artifacts": artifacts, "trace": trace, "conversation": convo}

    @app.post("/api/tasks/{task_id}/interrupt")
    def interrupt_task(task_id: str):
        """打断正在执行的任务（ADR-113）：取消当前云端 turn，任务停到「有结果」歇脚态；
        会话保留——用户直接在对话里说下一步，即接同一会话续传。不是取消任务。"""
        t = store.get_task(task_id)
        if not t:
            return JSONResponse({"error": "not_found"}, status_code=404)
        if t.status not in (TaskStatus.RUNNING, TaskStatus.QUEUED, TaskStatus.TRIAGE):
            return {"ok": False, "note": "当前没有在执行，无需打断。"}
        found = dispatcher.interrupt(task_id)
        if not found and t.status == TaskStatus.RUNNING:
            # 没有活跃线程（如重启后的孤儿运行）→ 直接安全收口（同 reconciler 语义）
            svc.activity(task_id, "已按你的要求停下。想继续就直接说下一步怎么做。")
            svc.to_review(task_id)
        return {"ok": True, "note": "正在停下…"}

    @app.delete("/api/tasks/{task_id}")
    def delete_task(task_id: str):
        """删任务（进入本地回收站，任意状态都可删）。
        若任务正在后台跑，其派发线程在 run_task 外层 try/except 里——任务记录一删，
        线程下次写已删目录会抛错被吞掉、优雅退出（不崩服务），云端会话最多空跑到自然结束。"""
        t = store.get_task(task_id)
        if not t:
            return JSONResponse({"error": "not_found", "message": "任务不存在"}, status_code=404)
        if not hasattr(store, "trash_task"):
            return JSONResponse({"error": "unsupported", "message": "当前存储不支持删除"}, status_code=400)
        item = store.trash_task(task_id)
        return {"deleted": bool(item), "trash_id": item.get("id") if item else None,
                "project_id": getattr(t, "project_id", None)}

    @app.get("/api/assistant")
    def assistant(workspace_id: str = WS_DEFAULT):
        return config.get_assistant(workspace_id).to_dict()

    # —— Oopz 会话持久化（ADR-110 Phase C）：服务端为真、localStorage 只当缓存 ——
    def _chat_project(workspace_id: str, ctx: str) -> Optional[str]:
        """ctx → 承载会话的项目：ws=隐藏工作区系统项目；p:<pid>=该项目（须存在）。"""
        if ctx == "ws":
            return store.get_or_create_workspace(workspace_id) if hasattr(store, "get_or_create_workspace") else None
        if ctx.startswith("p:"):
            pid = ctx[2:]
            return pid if store.get_project(pid) else None
        return None

    @app.get("/api/chat")
    def get_chat(workspace_id: str = WS_DEFAULT, ctx: str = "ws"):
        pid = _chat_project(workspace_id, ctx)
        if not pid:
            return {"messages": []}
        return {"messages": store.read_chat(pid) if hasattr(store, "read_chat") else []}

    @app.put("/api/chat")
    def put_chat(body: ChatIn):
        pid = _chat_project(body.workspace_id, body.ctx)
        if not pid or not hasattr(store, "write_chat"):
            return {"ok": False}
        msgs = [m for m in (body.messages or []) if isinstance(m, dict) and m.get("role") and m.get("text")]
        return {"ok": store.write_chat(pid, msgs)}

    def _chat_threads(workspace_id: str, ctx: str):
        pid = _chat_project(workspace_id, ctx)
        if not pid:
            return None
        from app.services.chat_threads import ChatThreadService
        return ChatThreadService(store.project_dir(pid))

    @app.get("/api/chat-threads")
    def list_chat_threads(workspace_id: str = WS_DEFAULT, ctx: str = "ws", q: str = "",
                          archived: bool = False):
        threads = _chat_threads(workspace_id, ctx)
        return threads.list(query=q, archived=archived) if threads else []

    @app.post("/api/chat-threads")
    def create_chat_thread(body: ChatThreadCreateIn):
        threads = _chat_threads(body.workspace_id, body.ctx)
        if not threads:
            return JSONResponse({"error": "bad_context"}, status_code=400)
        return threads.create(body.title)

    @app.get("/api/chat-threads/{thread_id}")
    def get_chat_thread(thread_id: str, workspace_id: str = WS_DEFAULT, ctx: str = "ws"):
        threads = _chat_threads(workspace_id, ctx)
        if not threads:
            return JSONResponse({"error": "bad_context"}, status_code=400)
        try:
            return threads.get(thread_id)
        except KeyError:
            return JSONResponse({"error": "not_found"}, status_code=404)

    @app.put("/api/chat-threads/{thread_id}/messages")
    def put_chat_thread_messages(thread_id: str, body: ChatThreadMessagesIn):
        threads = _chat_threads(body.workspace_id, body.ctx)
        if not threads:
            return JSONResponse({"error": "bad_context"}, status_code=400)
        try:
            return threads.write_messages(thread_id, body.messages)
        except KeyError:
            return JSONResponse({"error": "not_found"}, status_code=404)

    @app.patch("/api/chat-threads/{thread_id}")
    def update_chat_thread(thread_id: str, body: ChatThreadUpdateIn):
        threads = _chat_threads(body.workspace_id, body.ctx)
        if not threads:
            return JSONResponse({"error": "bad_context"}, status_code=400)
        try:
            return threads.update(thread_id, title=body.title, memory=body.memory,
                                  archived=body.archived)
        except KeyError:
            return JSONResponse({"error": "not_found"}, status_code=404)

    @app.get("/api/projects")
    def list_projects(workspace_id: str = WS_DEFAULT):
        out = []
        for s in projects.list_status(workspace_id):
            d = s.to_dict()
            d["has_unseen"] = any(_unseen(t) for t in store.tasks_of_project(d["id"]))
            # 首页所需的 quiet pulse 随列表一次返回，避免每个项目再发一次详情请求。
            d["pulse"] = project_pulse.latest(d["id"])
            out.append(d)
        return out

    @app.get("/api/projects/{project_id}")
    def project_detail(project_id: str):
        s = projects.status(project_id)
        if not s:
            return JSONResponse({"error": "not_found"}, status_code=404)
        tasks = store.tasks_of_project(project_id)
        return {**s.to_dict(), "has_unseen": any(_unseen(t) for t in tasks),
                "tasks": [_task_brief(t) for t in tasks],
                "pulse": project_pulse.latest(project_id)}

    @app.get("/api/projects/{project_id}/outcomes")
    def project_outcomes(project_id: str, limit: int = 8):
        if not projects.status(project_id):
            return JSONResponse({"error": "not_found"}, status_code=404)
        return project_pulse.recent(project_id, limit=limit)

    @app.delete("/api/projects/{project_id}")
    def delete_project(project_id: str):
        """删项目：项目目录连同任务/产物/SPEC/定时进入本地回收站。
        项目级资源保留以支持完整恢复；GitHub 远程仓库不受影响。"""
        if not store.get_project(project_id):
            return JSONResponse({"error": "not_found", "message": "项目不存在"}, status_code=404)
        if not hasattr(store, "trash_project"):
            return JSONResponse({"error": "unsupported", "message": "当前存储不支持删除"}, status_code=400)
        item = store.trash_project(project_id)
        return {"deleted": bool(item), "trash_id": item.get("id") if item else None,
                "resources_preserved": True}

    @app.get("/api/trash")
    def list_trash():
        if not hasattr(store, "list_trash"):
            return []
        return store.list_trash()

    @app.post("/api/trash/{trash_id}/restore")
    def restore_trash(trash_id: str):
        if not hasattr(store, "restore_trash"):
            return JSONResponse({"error": "unsupported"}, status_code=400)
        try:
            restored = store.restore_trash(trash_id)
        except (FileExistsError, FileNotFoundError, ValueError) as exc:
            return JSONResponse({"error": "restore_failed", "message": str(exc)}, status_code=409)
        if not restored:
            return JSONResponse({"error": "not_found", "message": "回收站条目不存在"}, status_code=404)
        return {"restored": True, **restored}

    @app.get("/api/home")
    def home(workspace_id: str = WS_DEFAULT, lang: str = "zh"):
        """首页互动区：今天完成了多少 + 一句有温度的评价（去掉一切 push 式提醒）。lang 跟随界面中英切换。"""
        from datetime import datetime, timezone
        today = datetime.now(timezone.utc).date().isoformat()
        done_today = running = 0
        for t in store.list_tasks(workspace_id):
            b = bucket_of(t.status)
            if b in (VisibleBucket.READY, VisibleBucket.DONE) and (t.updated_at or "")[:10] == today:
                done_today += 1
            elif b == VisibleBucket.RUNNING:
                running += 1
        # seed=当天+产出量 → 同一天同状态稳定一句（刷新不跳），换天/有新进展才换
        seed = f"{today}:{done_today}:{running}"
        return {"done_today": done_today, "running": running,
                **_encouragement(done_today, running, seed, lang)}

    @app.post("/api/tasks/{task_id}/seen")
    def mark_task_seen(task_id: str):
        return {"ok": bool(getattr(store, "mark_seen", lambda _x: False)(task_id))}

    @app.post("/api/projects")
    def create_project(body: ProjectIn):
        remote = (body.remote or "").strip()
        repo_info = None
        created_remote = False
        # ADR-116：项目必须绑仓库（file-system-base：仓库=项目大脑）——
        # 给了 remote 就链接已有仓库；没给就默认自动建（私有）；连 PAT 都没有 → 拒绝建项目并引导。
        # 校验/建仓都放在 create_project 之前：失败不留孤儿裸项目（修旧次序 bug）。
        if not remote:
            pat = (body.pat or "").strip() or config.get_effective_github_token(body.workspace_id)
            if not pat:
                return JSONResponse({"error": "no_pat",
                                     "message": "项目需要一个 GitHub 仓库来存放一切产出：填一个仓库地址，"
                                                "或先在「设置 → 代码仓库」连接 GitHub，Operra 会自动帮你建（私有）。"},
                                    status_code=400)
            try:
                from app.git import github
                repo_info = github.create_repo(pat, _repo_slug(body.repo_name or body.name), body.goal, private=True)
                remote = repo_info["clone_url"]
                created_remote = True
            except Exception as e:  # noqa: BLE001
                from app.git.github import humanize_github_error
                return JSONResponse({"error": "github_failed", "message": humanize_github_error(str(e))},
                                    status_code=502)
        else:
            token = config.resolve_github_token(body.workspace_id, body.pat)
            if remote.startswith(("http://", "https://")) and not token:
                return JSONResponse({"error": "no_pat",
                                     "message": "链接 GitHub 仓库前请先连接 GitHub，并确认凭证可以访问该仓库。"},
                                    status_code=400)
            try:
                from app.git import sync
                sync.remote_has_commits(remote, token)
            except Exception as exc:  # noqa: BLE001
                from app.git.sync import humanize_git_error
                return JSONResponse({"error": "repo_unreachable",
                                     "message": humanize_git_error(str(exc))}, status_code=502)
        p = projects.create_project(body.workspace_id, body.name, body.goal)
        try:
            adopt = _adopt_remote(p.id, remote, body.workspace_id, body.pat)
            if hasattr(store, "set_project_git"):
                stored_pat = "" if (body.pat and config.credential_vault_enabled) else (body.pat or None)
                store.set_project_git(p.id, remote=remote or None, pat=stored_pat)
                if body.pat and config.credential_vault_enabled:
                    config.set_project_github_pat(body.workspace_id, p.id, body.pat)
        except Exception as exc:  # noqa: BLE001
            store.purge_project(p.id) if hasattr(store, "purge_project") else store.delete_project(p.id)
            from app.git.sync import humanize_git_error
            message = humanize_git_error(str(exc))
            if created_remote:
                message += " GitHub 空仓库已经创建，可稍后用同一地址重新链接。"
            return JSONResponse({"error": "repo_adopt_failed", "message": message,
                                 "repo": repo_info}, status_code=502)
        return {"id": p.id, "name": p.name, "goal": p.goal, "remote": remote,
                "repo": repo_info, "adopt": adopt}

    @app.get("/api/projects/{project_id}/git")
    def get_project_git(project_id: str):
        g = store.get_project_git(project_id) if hasattr(store, "get_project_git") else {}
        ws_tok = config.get_effective_github_token(WS_DEFAULT)
        legacy_pat = (g.get("pat") or "").strip()
        proj_pat = config.get_project_github_pat(WS_DEFAULT, project_id) or legacy_pat
        connected = bool(config.resolve_github_token(WS_DEFAULT, legacy_pat, project_id=project_id))
        if legacy_pat and config.credential_vault_enabled:
            store.set_project_git(project_id, pat="")
        sync_ok = g.get("sync_ok")
        sync_message = g.get("sync_message", "")
        # 无可用凭据时不展示过期的「已同步」（避免与「未配置 PAT」矛盾）
        if not connected:
            sync_ok = False
            sync_message = ""
        return {"remote": g.get("remote", ""), "pat_set": bool(proj_pat),
                "github_connected": connected,
                "sync_ok": sync_ok, "sync_message": sync_message,
                "sync_at": g.get("sync_at", "")}

    @app.post("/api/projects/{project_id}/git")
    def set_project_git(project_id: str, body: ProjectGitIn):
        if not hasattr(store, "set_project_git"):
            return JSONResponse({"error": "unsupported"}, status_code=400)
        if not store.get_project(project_id):
            return JSONResponse({"error": "not_found", "message": "项目不存在"}, status_code=404)
        remote = (body.remote or "").strip()
        repo_info = None
        created_remote = False
        if body.create_repo:   # Operra 帮我建：用 PAT 在用户账号下建私有仓库
            pat = (body.pat or "").strip() or config.get_effective_github_token(WS_DEFAULT)
            if not pat:
                return JSONResponse({"error": "no_pat", "message": "自动建仓库需先在设置里填 GitHub PAT"}, status_code=400)
            try:
                from app.git import github
                p = store.get_project(project_id)
                repo_info = github.create_repo(pat, _repo_slug(p.name if p else "operra"),
                                               p.goal if p else "", private=True)
                remote = repo_info["clone_url"]
                created_remote = True
            except Exception as e:  # noqa: BLE001
                from app.git.github import humanize_github_error
                return JSONResponse({"error": "github_failed", "message": humanize_github_error(str(e))},
                                    status_code=502)
        if not remote:
            return JSONResponse({"error": "missing_remote", "message": "请填写仓库地址"}, status_code=400)
        token = config.resolve_github_token(WS_DEFAULT, body.pat or "", project_id=project_id)
        if remote.startswith(("http://", "https://")) and not token:
            return JSONResponse({"error": "no_pat", "message": "链接 GitHub 仓库前请先连接 GitHub"}, status_code=400)
        old = store.get_project_git(project_id) or {}
        try:
            from app.git import sync
            sync.remote_has_commits(remote, token)
            adopt = _adopt_remote(project_id, remote, WS_DEFAULT, body.pat or "")
        except Exception as exc:  # noqa: BLE001
            # adopt 可能已改过 origin；恢复旧 remote，但不覆盖原绑定元数据。
            try:
                if old.get("remote"):
                    sync.ensure_repo(store.project_dir(project_id), old["remote"])
            except Exception:  # noqa: BLE001
                pass
            from app.git.sync import humanize_git_error
            message = humanize_git_error(str(exc))
            if created_remote:
                message += " GitHub 空仓库已经创建，可稍后用同一地址重新链接。"
            return JSONResponse({"error": "repo_adopt_failed", "message": message,
                                 "repo": repo_info}, status_code=502)
        stored_pat = ("" if config.credential_vault_enabled else body.pat) if body.pat is not None else None
        g = store.set_project_git(project_id, remote=remote, pat=stored_pat)
        if body.pat is not None and config.credential_vault_enabled:
            config.set_project_github_pat(WS_DEFAULT, project_id, body.pat)
        return {"remote": g.get("remote", ""),
                "pat_set": bool(config.get_project_github_pat(WS_DEFAULT, project_id) or g.get("pat")),
                "adopt": adopt, "repo": repo_info}

    @app.get("/api/info")
    def info(workspace_id: str = WS_DEFAULT):
        from app.version import version as _ver
        return {"engine": CLOUD_QCA, "version": _ver(),
                "github_pat_set": config.github_pat_persisted(workspace_id),
                "github_connected": config.github_connected(workspace_id),
                "github_via_env": config.github_via_env(workspace_id),
                "qca_pat_set": config.qca_pat_persisted(workspace_id),
                "qca_connected": config.qca_connected(workspace_id),
                "qca_via_env": config.qca_via_env(workspace_id),
                "github_oauth_available": bool(os.environ.get("OPERRA_GITHUB_CLIENT_ID"))}

    @app.get("/api/about")
    def about_operra():
        """应用内简明用户指南；完整产品知识另供 Oopz 按需读取。"""
        try:
            return {"content": _ABOUT_DOC.read_text(encoding="utf-8"),
                    "source": "docs/10-user-guide.md"}
        except OSError:
            return JSONResponse({"error": "not_found", "message": "产品说明文档不存在"}, status_code=404)

    @app.get("/api/version")
    def app_version():
        """当前客户端版本（自更新检查的本地基准）。"""
        from app.version import version as _ver
        return {"version": _ver()}

    @app.post("/api/feedback")
    def submit_feedback(body: FeedbackIn):
        """一键反馈（支柱②）：采集反馈 + 版本 + 平台 +（可选）最近日志，本地落档；
        GitHub relay 模式先用公开 RSA key 本地加密，再以用户 PAT 投递；客户端不持中心私钥。"""
        text = (body.text or "").strip()
        if not text:
            return JSONResponse({"ok": False, "error": "empty", "message": "说点什么再提交吧"}, status_code=400)
        from app.version import version as _ver
        import platform as _plat
        import time as _time
        import uuid as _uuid
        fid = "fb_" + _uuid.uuid4().hex[:12]
        bundle = {
            "id": fid,
            "kind": body.kind if body.kind in ("bug", "idea", "annoyance") else "bug",
            "text": text[:8000],
            "context": (body.context or "")[:500],
            "version": _ver(),
            "platform": _plat.platform(),
            "ts": int(_time.time()),
        }
        if body.include_logs:
            bundle["logs"] = _tail_logs()
        # 本地 outbox 是确定性承诺；外网失败时保留 pending 状态，后续有界退避重试。
        try:
            feedback_path = feedback_outbox.save(bundle)
        except Exception:  # noqa: BLE001
            log.exception("feedback local save failed id=%s", fid)
            return JSONResponse({"ok": False, "error": "local_save_failed",
                                 "message": "反馈暂时无法安全保存，请稍后重试"}, status_code=500)
        # 立即尝试一次；失败状态持久化，由启动后的 outbox loop 继续退避重试。
        forwarded = False
        delivery_ready = _feedback_delivery_available(body.workspace_id)
        if delivery_ready:
            # GitHub/public-key 获取和 webhook 都是外网 I/O。先让用户拿到“本地已保存”的确定结果，
            # 再由 daemon 尽力转达，避免离线、relay 未部署或 GitHub 抖动卡住提交弹窗。
            threading.Thread(target=feedback_outbox.deliver, args=(feedback_path, _feedback_sender),
                             daemon=True, name=f"feedback-{fid}").start()
        else:
            log.info("feedback id=%s kind=%s forwarded=False queued=True delivery_ready=False len=%d",
                     fid, bundle["kind"], len(text))
        return {"ok": True, "id": fid, "forwarded": forwarded, "queued": True,
                "delivery_ready": delivery_ready}

    @app.post("/api/projects/{project_id}/sync")
    def sync_project(project_id: str):
        g = store.get_project_git(project_id) if hasattr(store, "get_project_git") else {}
        remote = g.get("remote", "")
        if not remote:
            return {"synced": False, "note": "未绑定仓库"}
        token = config.resolve_github_token(WS_DEFAULT, g.get("pat", ""), project_id=project_id)
        if not token:
            return {"synced": False, "note": "未配置 GitHub PAT（去设置填）"}
        try:
            from app.git import sync as gs
            pdir = store.project_dir(project_id)
            gs.ensure_repo(pdir, remote)
            sr = gs.sync_push_detailed(pdir, remote, token, "operra: 手动同步")
            if not sr.ok:
                if hasattr(store, "set_project_sync_meta"):
                    store.set_project_sync_meta(project_id, ok=False, message=sr.message)
                return {"synced": False, "code": sr.code, "note": sr.message}
            if hasattr(store, "bump_files_revision"):
                store.bump_files_revision(project_id, "manual_sync")
            if hasattr(store, "set_project_sync_meta"):
                store.set_project_sync_meta(project_id, ok=True, message="已与远端同步")
            return {"synced": True, "note": "已与远端同步"}
        except Exception as e:  # noqa: BLE001
            from app.git import sync as gs
            msg = gs.humanize_git_error(str(e))
            if hasattr(store, "set_project_sync_meta"):
                store.set_project_sync_meta(project_id, ok=False, message=msg)
            return {"synced": False, "note": msg}

    @app.post("/api/projects/{project_id}/pull")
    def pull_project(project_id: str):
        """从远端拉回 agent push 的产物（任务收尾 sync_pull 的显式版，供前端任务完成后刷新）。"""
        g = store.get_project_git(project_id) if hasattr(store, "get_project_git") else {}
        remote = g.get("remote", "")
        if not remote:
            return {"pulled": False, "note": "未绑定仓库"}
        token = config.resolve_github_token(WS_DEFAULT, g.get("pat", ""), project_id=project_id)
        if not token:
            return {"pulled": False, "note": "未配置 GitHub PAT（去设置填）"}
        try:
            from app.git import sync as gs
            pdir = store.project_dir(project_id)
            if not pdir:
                return {"pulled": False, "note": "项目目录不存在"}
            gs.ensure_repo(pdir, remote)
            pr = gs.pull_detailed(pdir, remote, token)
            if not pr.ok:
                if hasattr(store, "set_project_sync_meta"):
                    store.set_project_sync_meta(project_id, ok=False, message=pr.message)
                return {"pulled": False, "code": pr.code, "note": pr.message}
            if hasattr(store, "bump_files_revision"):
                store.bump_files_revision(project_id, "sync_pull")
            if hasattr(store, "set_project_sync_meta"):
                store.set_project_sync_meta(project_id, ok=True, message="已从远端拉回")
            return {"pulled": True, "note": "已从远端拉回"}
        except Exception as e:  # noqa: BLE001
            from app.git import sync as gs
            msg = gs.humanize_git_error(str(e))
            if hasattr(store, "set_project_sync_meta"):
                store.set_project_sync_meta(project_id, ok=False, message=msg)
            return {"pulled": False, "note": msg}

    @app.get("/api/settings/github")
    def get_github_settings(workspace_id: str = WS_DEFAULT):
        pat = config.get_github_pat(workspace_id)
        tok = config.get_effective_github_token(workspace_id)
        verification = config.get_github_verification(workspace_id)
        if config.github_via_env(workspace_id) and verification.get("status") == "unchecked":
            verification = {"status": "environment", "message": "由环境变量提供，尚未在界面验证"}
        return {"pat_set": config.github_pat_persisted(workspace_id),
                "connected": config.github_connected(workspace_id),
                "via_env": config.github_via_env(workspace_id),
                "pat_masked": config.mask_secret(pat or tok),
                "verification": verification}

    @app.post("/api/settings/github")
    def set_github_settings(body: GithubSettingsIn):
        candidate = (body.pat or "").strip()
        if not candidate:
            config.set_github_pat(body.workspace_id, "")
        elif os.environ.get("OPERRA_CREDENTIAL_VERIFY", "1") == "0":
            config.set_github_pat(body.workspace_id, candidate)
            config.set_github_verification(body.workspace_id, status="unchecked",
                                           message="验证已由隔离测试环境跳过")
        else:
            try:
                from app.git import github
                identity = github.whoami(candidate).get("login", "")
                if not identity:
                    raise ValueError("GitHub 未返回账号身份")
            except Exception as exc:  # noqa: BLE001
                from app.git.github import humanize_github_error
                return JSONResponse({"error": "credential_invalid",
                                     "message": humanize_github_error(str(exc)),
                                     "verification": {"status": "invalid"}}, status_code=400)
            config.set_github_pat(body.workspace_id, candidate)
            config.set_github_verification(body.workspace_id, status="verified", identity=identity,
                                           message="账号身份已验证；具体仓库权限会在绑定时复核")
        pat = config.get_github_pat(body.workspace_id)
        return {"pat_set": config.github_pat_persisted(body.workspace_id),
                "connected": config.github_connected(body.workspace_id),
                "via_env": config.github_via_env(body.workspace_id),
                "pat_masked": config.mask_secret(pat),
                "verification": config.get_github_verification(body.workspace_id)}

    # —— QCA PAT（任务运行时 + Oopz 都跑在 QCA;客户自带 token 计费）——
    @app.get("/api/settings/qca")
    def get_qca_settings(workspace_id: str = WS_DEFAULT):
        pat = config.get_effective_qca_pat(workspace_id)
        verification = config.get_qca_verification(workspace_id)
        if config.qca_via_env(workspace_id) and verification.get("status") == "unchecked":
            verification = {"status": "environment", "message": "由环境变量提供，尚未在界面验证"}
        return {"pat_set": config.qca_pat_persisted(workspace_id),
                "connected": config.qca_connected(workspace_id),
                "via_env": config.qca_via_env(workspace_id),
                "pat_masked": config.mask_secret(pat),
                "region": config.get_qca_region(workspace_id),
                "verification": verification,
                "lui_engine": config.get_lui_engine(workspace_id),
                "oopz_env": "operra-oopz-env", "task_env": "operra-rt-env"}

    @app.post("/api/settings/qca")
    def set_qca_settings(body: QcaSettingsIn):
        candidate = (body.pat or "").strip()
        models = []
        if not candidate:
            config.set_qca_pat(body.workspace_id, "")
        elif os.environ.get("OPERRA_CREDENTIAL_VERIFY", "1") == "0":
            config.set_qca_pat(body.workspace_id, candidate)
            config.set_qca_verification(body.workspace_id, status="unchecked",
                                        message="验证已由隔离测试环境跳过")
        else:
            try:
                from app.engine.qca_endpoint import apply_region, verify_pat
                region, models = verify_pat(candidate, config.get_qca_region(body.workspace_id))
            except Exception as exc:  # noqa: BLE001
                return JSONResponse({"error": "credential_invalid",
                                     "message": "运行 Token 验证失败：" + str(exc)[:180],
                                     "verification": {"status": "invalid"}}, status_code=400)
            config.set_qca_pat(body.workspace_id, candidate)
            config.set_qca_region(body.workspace_id, region)
            apply_region(region)
            config.set_qca_verification(body.workspace_id, status="verified", models=models,
                                        message=("已连接 Qoder 中国站" if region == "cn" else "已连接 Qoder 国际站"))
        os.environ["QODER_PAT"] = candidate
        # 换了 PAT → 清掉任务运行时缓存 + Oopz 缓存，两边各自重新 provision
        os.environ.pop("QCA_AGENT_ID", None)
        os.environ.pop("QCA_ENV_ID", None)
        os.environ.pop("QCA_OOPZ_ENV_ID", None)
        config.set_oopz_env_id(body.workspace_id, "")
        if hasattr(lui_agent, "reset"):
            lui_agent.reset()
        pat = config.get_qca_pat(body.workspace_id)
        return {"pat_set": config.qca_pat_persisted(body.workspace_id),
                "connected": config.qca_connected(body.workspace_id),
                "via_env": config.qca_via_env(body.workspace_id),
                "pat_masked": config.mask_secret(pat),
                "region": config.get_qca_region(body.workspace_id),
                "verification": config.get_qca_verification(body.workspace_id)}

    @app.get("/api/qca/models")
    def list_qca_models(workspace_id: str = WS_DEFAULT):
        """当前 PAT 下可用的 QCA 模型（建任务时选，选定后不可改）。"""
        pat = config.get_effective_qca_pat(workspace_id)
        if not pat:
            return {"models": [], "default": ""}
        from app.engine.qca_provision import DEFAULT_MODEL, list_enabled_models, resolve_enabled_model
        try:
            resp_items = []
            from app.engine import qca_provision as qp
            raw = qp._req("GET", "/models", pat)  # noqa: SLF001 — 需要 display_name
            items = (raw.get("data") if isinstance(raw, dict) else raw) or []
            for m in items:
                if m.get("is_enabled") and m.get("id"):
                    resp_items.append({"id": m["id"], "display_name": m.get("display_name") or m["id"]})
            default = resolve_enabled_model(pat)
            return {"models": resp_items, "default": default}
        except Exception as e:  # noqa: BLE001
            log.warning("list_qca_models failed: %s", e)
            enabled = list_enabled_models(pat)
            if not enabled and config.get_qca_region(workspace_id) == "cn":
                enabled = [DEFAULT_MODEL]  # CN docs expose ultimate even when /models is unavailable
            return {"models": [{"id": m, "display_name": m} for m in enabled],
                    "default": resolve_enabled_model(pat) if enabled else DEFAULT_MODEL}

    # —— GitHub 一键连接（OAuth 设备流，免手贴 PAT）——
    @app.get("/api/settings/github/oauth_status")
    def gh_oauth_status(workspace_id: str = WS_DEFAULT):
        return {"client_id_set": bool(os.environ.get("OPERRA_GITHUB_CLIENT_ID")),
                **github_oauth_monitor.public_status(workspace_id)}

    @app.post("/api/settings/github/connect/start")
    def gh_connect_start(body: Optional[ConnectStartIn] = None):
        cid = os.environ.get("OPERRA_GITHUB_CLIENT_ID")
        if not cid:
            return JSONResponse({"error": "no_client_id",
                                 "message": "需先注册 GitHub OAuth App 并设置 OPERRA_GITHUB_CLIENT_ID"}, status_code=400)
        try:
            from app.git import github_oauth
            r = github_oauth.start_device_flow(cid)
        except zlib.error as e:
            log.exception("GitHub OAuth package/response decompression failed: %s", e)
            return JSONResponse({
                "error": "package_integrity",
                "message": ("Operra 安装文件或网络响应不完整。请退出应用，移除当前版本，"
                            "再使用发布页的安装脚本重新下载；安装脚本会校验 SHA-256。"),
            }, status_code=502)
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"error": "github", "message": str(e)}, status_code=502)
        if not r.get("device_code") or not r.get("user_code") or not r.get("verification_uri"):
            return JSONResponse({"error": "github", "message": r.get("error") or "invalid_device_flow"},
                                status_code=502)
        workspace_id = (body or ConnectStartIn()).workspace_id
        public = config.set_github_oauth_pending(workspace_id, r)
        github_oauth_monitor.start(workspace_id)
        return public

    @app.post("/api/settings/github/connect/poll")
    def gh_connect_poll(body: ConnectPollIn):
        # Compatibility endpoint for older clients. New clients only read status;
        # the server monitor owns the actual GitHub polling lifecycle.
        return github_oauth_monitor.poll_once(body.workspace_id)

    @app.get("/api/workspace")
    def workspace():
        """工作区级隐藏项目 id（存文件历史/记忆/偏好；不上首页）。浮窗在工作台上下文上传文件落这里。"""
        pid = store.get_or_create_workspace(WS_DEFAULT) if hasattr(store, "get_or_create_workspace") else None
        return {"project_id": pid}

    @app.post("/api/projects/{project_id}/files")
    def upload_project_file(project_id: str, body: FileUploadIn):
        """往项目仓库 inputs/ 写一个文本文件（浮窗对话上传用；复用上传白名单+大小+消毒）。"""
        name = (body.name or "").strip()
        if not name or not body.content:
            return JSONResponse({"error": "empty", "message": "文件名或内容为空"}, status_code=400)
        sensitive = _sensitive_upload_reason(name, body.content)
        if sensitive:
            return JSONResponse({"error": "sensitive_file",
                                 "message": sensitive + "。请在设置里的凭证/资源中安全配置，不要作为任务文件上传。"},
                                status_code=400)
        ext = os.path.splitext(name)[1].lower()
        if ext not in _ALLOWED_UPLOAD_EXT:
            return JSONResponse({"error": "bad_type", "message": "只支持文本类文件"}, status_code=400)
        if len(body.content.encode("utf-8")) > 1_048_576:
            return JSONResponse({"error": "too_big", "message": "文件超过 1MB"}, status_code=400)
        pdir = store.project_dir(project_id) if hasattr(store, "project_dir") else None
        if not pdir:
            return JSONResponse({"error": "no_project", "message": "项目不存在"}, status_code=404)
        import re as _re
        safe = _re.sub(r"[^A-Za-z0-9._一-鿿-]", "_", os.path.basename(name)) or "upload.txt"
        inp = Path(pdir) / "inputs"
        inp.mkdir(parents=True, exist_ok=True)
        (inp / safe).write_text(body.content, encoding="utf-8")
        if hasattr(store, "bump_files_revision"):
            store.bump_files_revision(project_id, "upload")
        return {"ok": True, "path": "inputs/" + safe}

    @app.get("/api/projects/{project_id}/files")
    def project_files(project_id: str):
        if not hasattr(store, "project_dir"):
            return []
        try:
            d = Path(store.project_dir(project_id))
        except Exception:  # noqa: BLE001
            return JSONResponse({"error": "not_found"}, status_code=404)
        if not d.exists():
            return JSONResponse({"error": "not_found"}, status_code=404)
        out = []
        for f in sorted(d.rglob("*")):
            if f.is_file() and ".git" not in f.parts and ".operra" not in f.parts:
                out.append({"path": str(f.relative_to(d)), "size": f.stat().st_size})
        # Deliverable-first read projection: repository layout stays untouched, while
        # the UI gets source Task + verification and can keep brain files advanced.
        from app.services.deliverable_inbox import build_file_inbox, file_bucket
        task_artifacts = []
        conventional = [f["path"] for f in out if file_bucket(f["path"], set()) == "deliverable"]
        for task in store.tasks_of_project(project_id):
            events = store.get_events(task.id)
            # Historical QCA runs often committed a report but did not emit ARTIFACT.
            # Recover honest Task provenance only when the goal/result text names the
            # exact existing deliverable path; mark it as "mentioned", not registered.
            result_text = "\n".join(
                [getattr(task, "goal", "") or ""]
                + [str(event.payload.get("text") or "") for event in events
                   if event.type == EventType.ACTIVITY]
            )
            for path in conventional:
                if path in result_text:
                    task_artifacts.append({"kind": "file", "ref": path, "task_id": task.id,
                                           "task_title": task.title, "provenance": "mentioned"})
            for event in events:
                if event.type == EventType.ARTIFACT:
                    task_artifacts.append({**event.payload, "task_id": task.id, "task_title": task.title,
                                           "provenance": "registered"})
        return build_file_inbox(out, task_artifacts)

    @app.get("/api/projects/{project_id}/file")
    def project_file(project_id: str, path: str):
        d = Path(store.project_dir(project_id)).resolve()
        f = (d / path).resolve()
        try:                                        # 防目录穿越（按路径分量比较，避免同前缀兄弟目录绕过）
            f.relative_to(d)
        except ValueError:
            return JSONResponse({"error": "bad_path"}, status_code=400)
        if not f.exists() or not f.is_file():
            return JSONResponse({"error": "not_found"}, status_code=404)
        try:
            return {"path": path, "content": f.read_text()}
        except Exception:  # noqa: BLE001
            return {"path": path, "content": "（二进制或无法以文本读取）"}

    @app.get("/api/projects/{project_id}/raw")
    def project_file_raw(project_id: str, path: str):
        """原始字节（按内容类型返回）：给图片等可在浏览器直接渲染的格式用。复用同样的防穿越校验。"""
        d = Path(store.project_dir(project_id)).resolve()
        f = (d / path).resolve()
        try:
            f.relative_to(d)
        except ValueError:
            return JSONResponse({"error": "bad_path"}, status_code=400)
        if not f.exists() or not f.is_file():
            return JSONResponse({"error": "not_found"}, status_code=404)
        import mimetypes
        mt = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        return FileResponse(str(f), media_type=mt)

    @app.get("/api/projects/{project_id}/download")
    def download_project_file(project_id: str, path: str):
        """显式下载：项目内文件按附件返回（Content-Disposition: attachment），补齐 J3「预览/下载」的下载侧。"""
        d = Path(store.project_dir(project_id)).resolve()
        f = (d / path).resolve()
        try:
            f.relative_to(d)
        except ValueError:
            return JSONResponse({"error": "bad_path"}, status_code=400)
        if ".git" in f.parts or ".operra" in f.parts:
            return JSONResponse({"error": "bad_path"}, status_code=400)
        if not f.exists() or not f.is_file():
            return JSONResponse({"error": "not_found"}, status_code=404)
        return FileResponse(str(f), media_type="application/octet-stream", filename=f.name)

    @app.get("/api/projects/{project_id}/browse/{file_path:path}")
    def browse_project_file(project_id: str, file_path: str):
        """提供项目静态文件；HTML 注入选区桥并在无同源权限的 sandbox 中预览。"""
        d = Path(store.project_dir(project_id)).resolve()
        f = (d / file_path).resolve()
        try:
            f.relative_to(d)
        except ValueError:
            return JSONResponse({"error": "bad_path"}, status_code=400)
        if ".git" in f.parts or ".operra" in f.parts:
            return JSONResponse({"error": "bad_path"}, status_code=400)
        if not f.exists() or not f.is_file():
            return JSONResponse({"error": "not_found"}, status_code=404)
        import mimetypes
        mt = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if mt == "text/html":
            # 项目 HTML 是不可信交付物。iframe 不给 allow-same-origin，避免脚本访问本地 API；
            # 只用 postMessage 把用户当前选区送给父页，保留局部批注体验（ADR-144）。
            content = f.read_text(encoding="utf-8", errors="replace")
            bridge = """<script>
(() => {
  const sendSelection = () => {
    const text = String(window.getSelection ? window.getSelection() : '').trim().slice(0, 3000);
    if (text) parent.postMessage({type: 'operra.preview.selection', text}, '*');
  };
  document.addEventListener('selectionchange', sendSelection, {passive: true});
  document.addEventListener('mouseup', sendSelection, {passive: true});
  document.addEventListener('keyup', sendSelection, {passive: true});
})();
</script>"""
            lower = content.lower()
            head = lower.find("<head")
            head_end = lower.find(">", head) if head >= 0 else -1
            # 放到 <head> 起始处：保留 doctype/标准模式，也先于页面自带 meta CSP 注册选区监听。
            rendered = (content[:head_end + 1] + bridge + content[head_end + 1:]
                        if head_end >= 0 else bridge + content)
            return HTMLResponse(rendered, headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": (
                    "frame-ancestors 'self'; connect-src 'none'; form-action 'none'; "
                    "object-src 'none'; frame-src 'none'; worker-src 'none'; base-uri 'none'"
                ),
                "X-Content-Type-Options": "nosniff",
            })
        return FileResponse(str(f), media_type=mt)

    @app.post("/api/tasks/clarify")
    def clarify_task(body: ClarifyIn):
        """正式建任务前先让 AI 提澄清问题；空串=已清楚/未配 PAT→上层直接建。"""
        if clarifier is None:
            return {"question": ""}
        return {"question": clarifier.clarify(body.goal)}

    @app.post("/api/tasks")
    def create_task(body: TaskCreateIn):
        goal = body.goal
        # 上传的参考文件 → 写进项目仓库（inputs/），随 git 同步给云端 agent
        if body.file_name and body.file_content:
            sensitive = _sensitive_upload_reason(body.file_name, body.file_content)
            if sensitive:
                return JSONResponse({"error": "sensitive_file",
                                     "message": sensitive + "。请在设置里的凭证/资源中安全配置，不要作为任务文件上传。"},
                                    status_code=400)
            ext = os.path.splitext(body.file_name)[1].lower()
            if ext not in _ALLOWED_UPLOAD_EXT:
                return JSONResponse({"error": "bad_type", "message": "只支持文本类文件（参考 QCA 要求，不收二进制）"}, status_code=400)
            if len(body.file_content.encode("utf-8")) > 1_048_576:
                return JSONResponse({"error": "too_big", "message": "文件超过 1MB"}, status_code=400)
            pdir = store.project_dir(body.project_id) if (body.project_id and hasattr(store, "project_dir")) else None
            if not pdir:   # 没有可写入的项目仓库就别静默吞掉用户的文件
                return JSONResponse({"error": "no_project",
                                     "message": "上传参考文件需要任务挂在一个已存在的项目下"}, status_code=400)
            import re as _re
            safe = _re.sub(r"[^A-Za-z0-9._一-鿿-]", "_", os.path.basename(body.file_name)) or "upload.txt"
            inp = Path(pdir) / "inputs"
            inp.mkdir(parents=True, exist_ok=True)
            (inp / safe).write_text(body.file_content, encoding="utf-8")
            goal += f"\n\n（已上传参考文件：inputs/{safe}，请先读它再动手。）"
        if (body.clarification or "").strip():
            goal += f"\n\n（用户补充：{body.clarification.strip()}）"
        qca_model = None
        pat = config.get_effective_qca_pat(body.workspace_id)
        if pat:
            from app.engine.qca_provision import pick_task_model
            try:
                raw = (body.qca_model or "").strip() or None
                qca_model = pick_task_model(pat, model=raw)
            except ValueError as e:
                return JSONResponse({"error": "bad_model", "message": str(e)}, status_code=400)
        elif (body.qca_model or "").strip():
            return JSONResponse({"error": "no_pat", "message": "请先在设置中配置 QCA PAT"}, status_code=400)
        t = svc.create_task(body.workspace_id, goal, project_id=body.project_id, qca_model=qca_model)
        svc.submit(t.id)
        _dispatch_bg(t.id)
        return _task_brief(store.get_task(t.id))

    # 注：原 POST /api/tasks/{id}/accept 已删（ADR-079：DONE 折叠进「有结果即完成」，无显式验收）。

    @app.post("/api/tasks/{task_id}/message")
    def task_message(task_id: str, body: TaskMessageIn):
        """任务内持续对话：按任务当前状态把消息接到它的连续会话上（ADR-020 用途A）。"""
        t = store.get_task(task_id)
        if not t:
            return JSONResponse({"error": "not_found"}, status_code=404)
        text = (body.text or "").strip()
        if not text:
            return {"ok": False, "note": "空消息"}
        if t.status == TaskStatus.REVIEW:
            svc.revise(task_id, text)
            _dispatch_bg(task_id)
            return {"ok": True, "note": "收到，按你的反馈继续。"}
        if t.status == TaskStatus.NEEDS_INPUT:
            # 先唤醒正在等卡点的派发线程（UX-1：它会自己 provide_input 收口并续跑同一条流）；
            # 没有线程在等（如重启后孤儿态）才走老路：直接记录回答 + 重新派发。
            if dispatcher.resolve_checkpoint(task_id, Decision("answer", text=text, note=text)):
                return {"ok": True, "note": "收到，继续执行。"}
            svc.provide_input(task_id, text)
            _dispatch_bg(task_id)
            return {"ok": True, "note": "收到，继续执行。"}
        if t.status in (TaskStatus.RUNNING, TaskStatus.QUEUED, TaskStatus.TRIAGE):
            store.append_event(task_id, EventType.INPUT_PROVIDED, {"answer": text, "kind": "followup"})
            return {"ok": True, "note": "正在执行中，已记下，本轮完成后接着执行。"}
        if t.status in TERMINAL:   # 任务永远可追加（ADR-075）：已结束也能重新打开继续干
            svc.reopen(task_id, text)
            _dispatch_bg(task_id)
            return {"ok": True, "note": "收到，接着这个任务继续干。"}
        return {"ok": False, "note": f"当前状态（{t.status.value}）暂时无法追加。"}

    @app.get("/api/tasks/{task_id}/stream")
    async def stream(task_id: str, after_seq: int = Query(0, ge=0)):
        """任务 SSE：轮询事件 + 打字机 partial；支持 after_seq 断线续传；keepalive 防代理超时。"""
        STREAM_MAX_SEC = 7200          # 单连接最长 2h，超时发 stream.timeout 供客户端重连
        KEEPALIVE_SEC = 15

        async def gen():
            last_seq = after_seq
            last_partial = ""
            last_pgen = 0
            started = time.monotonic()
            last_ping = started
            task0 = store.get_task(task_id)
            project_id = task0.project_id if task0 else None
            last_files_rev = 0
            if project_id and hasattr(store, "files_revision"):
                last_files_rev, _ = store.files_revision(project_id)
            while time.monotonic() - started < STREAM_MAX_SEC:
                events = store.get_events(task_id, after_seq=last_seq)
                for e in events:
                    last_seq = e.seq
                    frame = {"type": e.type, "payload": e.payload, "seq": e.seq, "ts": e.ts}
                    yield f"data: {json.dumps(frame, ensure_ascii=False)}\n\n"
                p = dispatcher.partial_text(task_id) if hasattr(dispatcher, "partial_text") else None
                pgen = dispatcher.partial_gen(task_id) if hasattr(dispatcher, "partial_gen") else 0
                cur_partial = p or ""
                if cur_partial != last_partial or pgen != last_pgen:
                    last_partial = cur_partial
                    last_pgen = pgen
                    yield f"data: {json.dumps({'type': 'task.partial', 'text': cur_partial}, ensure_ascii=False)}\n\n"
                if project_id and hasattr(store, "files_revision"):
                    rev, freason = store.files_revision(project_id)
                    if rev > last_files_rev:
                        last_files_rev = rev
                        yield f"data: {json.dumps({'type': 'project.files_changed', 'project_id': project_id, 'reason': freason, 'rev': rev}, ensure_ascii=False)}\n\n"
                t = store.get_task(task_id)
                if t is None:
                    yield f"data: {json.dumps({'type': 'stream.end', 'status': 'gone'})}\n\n"
                    return
                if t.status in TERMINAL or t.status == TaskStatus.REVIEW:
                    rev_out = 0
                    if project_id and hasattr(store, "files_revision"):
                        rev_out, _ = store.files_revision(project_id)
                    yield f"data: {json.dumps({'type': 'stream.end', 'status': t.status.value, 'files_rev': rev_out}, ensure_ascii=False)}\n\n"
                    return
                now = time.monotonic()
                if now - last_ping >= KEEPALIVE_SEC:
                    last_ping = now
                    yield ": keepalive\n\n"
                running = t and t.status in (TaskStatus.RUNNING, TaskStatus.QUEUED, TaskStatus.TRIAGE)
                await asyncio.sleep(0.05 if running else 0.3)
            yield f"data: {json.dumps({'type': 'stream.timeout'})}\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")

    # —— 资源管理（用户在前端管理 skills/mcp/凭证/files；project_id 给定=项目级，否则工作区级）——
    @app.get("/api/resources")
    def list_resources(workspace_id: str = WS_DEFAULT, type: Optional[str] = None,
                       project_id: Optional[str] = None):
        rtype = ResourceType(type) if type else None
        out = [_res_brief(r.masked()) for r in resources.list(workspace_id, rtype, project_id)]
        # 纯文件技能（UX-8，还 ADR-110 的债）：agent 直接丢进仓库 skills/*.md、未登记 DB 的
        # 也要进「技能」芯片列表——文件是事实源，UI 不该看不见它们。
        if project_id and (rtype is None or rtype == ResourceType.SKILL) \
                and hasattr(store, "list_skill_files"):
            known = {r["name"] for r in out if r.get("type") == "skill"}
            for sf in store.list_skill_files(project_id):
                if sf["name"] in known:
                    continue
                out.append({"id": f"file:{project_id}:{sf['name']}", "type": "skill",
                            "name": sf["name"], "source": "file", "secret": False,
                            "payload": {"instructions": sf.get("instructions", "")},
                            "updated_at": "", "has_auth": False})
        return out

    @app.post("/api/resources")
    def add_resource(body: ResourceIn):
        try:
            r = resources.add(body.workspace_id, ResourceType(body.type), body.name,
                              body.payload, body.secret, body.project_id)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        return _res_brief(r.masked())

    def _skill_file_project(r) -> Optional[str]:
        """技能资源对应的仓库：项目级→该项目；工作区级→隐藏 workspace 系统项目（ADR-110）。"""
        if getattr(r, "project_id", None):
            return r.project_id
        if hasattr(store, "get_or_create_workspace"):
            try:
                return store.get_or_create_workspace(r.workspace_id)
            except Exception:  # noqa: BLE001
                return None
        return None

    def _sync_skill_file(r) -> None:
        """技能双写：DB 行是索引，仓库 skills/<名>.md 是正文事实源（ADR-110）。"""
        pid = _skill_file_project(r)
        if pid and hasattr(store, "write_skill_file"):
            p = r.payload or {}
            store.write_skill_file(pid, r.name, p.get("instructions", ""),
                                   skill_id=p.get("skill_id", ""), qca_type=p.get("qca_type", ""))

    @app.put("/api/resources/{resource_id}")
    def update_resource(resource_id: str, body: ResourceUpdateIn):
        """二次更新一个资源的 payload（MCP 改 URL/鉴权、凭证改值）。
        merge 语义：传了的 key 覆盖，没传的沿用旧值——所以前端对密文留空＝保持不变。
        clear_auth=True 显式删掉 MCP 的鉴权头。"""
        r = resources.get(resource_id)
        if not r:
            return JSONResponse({"error": "not_found", "message": "资源不存在"}, status_code=404)
        merged = {**(r.payload or {}), **(body.payload or {})}
        if body.clear_auth:
            merged.pop("headers", None)
        resources.update(resource_id, merged)
        r = resources.get(resource_id)
        if r.type == ResourceType.SKILL:
            _sync_skill_file(r)
        return _res_brief(r.masked())

    @app.delete("/api/resources/{resource_id}")
    def delete_resource(resource_id: str):
        if resource_id.startswith("file:"):   # 纯文件技能（UX-8）：删的就是仓库里的 skills/<名>.md
            _, pid, name = resource_id.split(":", 2)
            ok = hasattr(store, "delete_skill_file") and store.delete_skill_file(pid, name)
            return {"deleted": bool(ok)}
        r = resources.get(resource_id)
        if r and r.type == ResourceType.SKILL:   # 技能：连仓库里的正文文件一起删
            pid = _skill_file_project(r)
            if pid and hasattr(store, "delete_skill_file"):
                store.delete_skill_file(pid, r.name)
            # 云端登记过的技能同步删掉（尽力而为：云端不可用不阻断本地删除，最坏留个 orphan）
            sid = (r.payload or {}).get("skill_id")
            if sid and config.qca_connected(r.workspace_id):
                try:
                    dispatcher.registry.get().delete_skill(sid)
                except Exception:  # noqa: BLE001
                    pass
        return {"deleted": resources.delete(resource_id)}

    # —— 定时任务（项目级，ADR-082）——
    @app.get("/api/projects/{project_id}/schedules")
    def list_schedules(project_id: str):
        items = store.list_schedules(project_id)
        for raw in items:
            if raw.get("provider") == _sched.QCA_DEPLOYMENT:
                _sync_cloud_schedule_bg(raw)
            elif _schedule_provider() != _sched.LOCAL_LEGACY:
                _migrate_legacy_schedule_bg(raw)
        return [_sched.Schedule.from_dict(s).to_dict() for s in store.list_schedules(project_id)]

    @app.post("/api/projects/{project_id}/schedules")
    def add_schedule(project_id: str, body: ScheduleIn):
        if not store.project_dir(project_id):
            return JSONResponse({"error": "no_project"}, status_code=400)
        goal = (body.goal or "").strip()
        if not goal:
            return JSONResponse({"error": "no_goal", "message": "定时任务要做什么？填个目标"}, status_code=400)
        err = _sched.validate(body.kind, body.minutes, body.at, body.weekday)
        if err:
            return JSONResponse({"error": "bad_spec", "message": err}, status_code=400)
        outcome_err = _sched.validate_outcome(body.run_mode, body.target_artifact)
        if outcome_err:
            return JSONResponse({"error": "bad_outcome", "message": outcome_err}, status_code=400)
        # 模型选择（UX-7）：与手动建任务同一套校验口径
        qca_model = ""
        raw_model = (body.qca_model or "").strip()
        if raw_model:
            pat = config.get_effective_qca_pat(WS_DEFAULT)
            if not pat:
                return JSONResponse({"error": "no_pat", "message": "请先在设置中配置 QCA PAT"}, status_code=400)
            from app.engine.qca_provision import pick_task_model
            try:
                qca_model = pick_task_model(pat, model=raw_model)
            except ValueError as e:
                return JSONResponse({"error": "bad_model", "message": str(e)}, status_code=400)
        from datetime import datetime as _dt
        now = _dt.now()
        provider = _schedule_provider()
        sch = _sched.Schedule(id="", project_id=project_id, goal=goal, kind=body.kind,
                              minutes=body.minutes, at=body.at, weekday=body.weekday,
                              qca_model=qca_model, created_at=now.isoformat(),
                              run_mode=body.run_mode,
                              target_artifact=(body.target_artifact or "").strip(),
                              provider=provider)
        if provider == _sched.LOCAL_LEGACY:
            sch.next_run = _sched.next_run(sch, now).isoformat()
            return store.add_schedule(sch.to_dict())

        if not config.qca_connected(WS_DEFAULT):
            return JSONResponse({"error": "no_pat", "message": "请先在设置中配置 QCA PAT"}, status_code=400)
        remote, token = _schedule_repo(sch)
        if not remote:
            return JSONResponse({"error": "no_repo", "message": "云端定时需要项目先绑定 GitHub 仓库"}, status_code=400)
        if not token:
            return JSONResponse({"error": "no_github", "message": "云端定时需要可用的 GitHub 授权"}, status_code=400)

        # 先拿本地 schedule id；QCA 创建成功并回填 deployment_id 后，再把完整状态一次推入项目大脑。
        saved = store.add_schedule(sch.to_dict())
        sch = _sched.Schedule.from_dict(saved)
        dep = None
        try:
            adapter = _schedule_adapter(sch)
            dep = adapter.create_deployment(_deployment_body(sch, adapter, remote, token))
            updated = store.update_schedule(sch.id, **_deployment_projection(dep))
            sch = _sched.Schedule.from_dict(updated)
            sync_ok, sync_message = _push_schedule_state(sch, "operra: add cloud schedule")
            if not sync_ok:
                raise RuntimeError(sync_message or "项目仓库同步失败")
            return _sched.Schedule.from_dict(updated).to_dict()
        except Exception as exc:  # noqa: BLE001
            if dep and dep.get("id"):
                try:
                    _schedule_adapter(sch).archive_deployment(dep["id"])
                except Exception:  # noqa: BLE001
                    pass
            store.delete_schedule(sch.id)
            if dep and dep.get("id"):
                _push_schedule_state(sch, "operra: roll back cloud schedule")
            return JSONResponse({"error": "cloud_schedule_failed", "message": str(exc)}, status_code=502)

    @app.post("/api/schedules/{schedule_id}/toggle")
    def toggle_schedule(schedule_id: str):
        s = store.get_schedule(schedule_id)
        if not s:
            return JSONResponse({"error": "not_found"}, status_code=404)
        sched = _sched.Schedule.from_dict(s)
        if sched.provider == _sched.QCA_DEPLOYMENT:
            if not sched.deployment_id:
                return JSONResponse({"error": "not_provisioned", "message": "云端计划尚未创建完成"}, status_code=409)
            try:
                adapter = _schedule_adapter(sched)
                dep = (adapter.pause_deployment(sched.deployment_id) if sched.enabled
                       else adapter.unpause_deployment(sched.deployment_id))
                updated = store.update_schedule(schedule_id, **_deployment_projection(dep))
                current = _sched.Schedule.from_dict(updated)
                sync_ok, sync_message = _push_schedule_state(current, "operra: update cloud schedule")
                if not sync_ok:
                    updated = store.update_schedule(schedule_id,
                                                    sync_error=sync_message or "计划状态同步失败")
                return updated
            except Exception as exc:  # noqa: BLE001
                return JSONResponse({"error": "cloud_schedule_failed", "message": str(exc)}, status_code=502)
        updated = store.update_schedule(schedule_id, enabled=not s.get("enabled", True))
        current = _sched.Schedule.from_dict(updated)
        sync_ok, sync_message = _push_schedule_state(current, "operra: update schedule")
        if not sync_ok:
            updated = store.update_schedule(schedule_id, sync_error=sync_message or "计划状态同步失败")
        return updated

    @app.post("/api/schedules/{schedule_id}/run-now")
    def run_schedule_now(schedule_id: str):
        from datetime import datetime as _dt
        s = store.get_schedule(schedule_id)
        if not s:
            return JSONResponse({"error": "not_found"}, status_code=404)
        sched = _sched.Schedule.from_dict(s)
        if sched.provider == _sched.QCA_DEPLOYMENT:
            if not sched.deployment_id:
                return JSONResponse({"error": "not_provisioned"}, status_code=409)
            try:
                run = _schedule_adapter(sched).run_deployment(sched.deployment_id)
                tid = _adopt_cloud_run(sched, run) if run.get("session_id") else ""
                return {"ok": True, "task_id": tid, "run": {
                    "cloud_run_id": run.get("id", ""), "session_id": run.get("session_id", ""),
                    "task_id": tid, "status": "running"}}
            except Exception as exc:  # noqa: BLE001
                return JSONResponse({"error": "cloud_schedule_failed", "message": str(exc)}, status_code=502)
        tid = scheduler._fire(s, _dt.now())
        latest = store.get_schedule(schedule_id) or {}
        runs = latest.get("runs") or []
        return {"ok": bool(tid), "task_id": tid, "run": runs[-1] if runs else None}

    @app.delete("/api/schedules/{schedule_id}")
    def delete_schedule(schedule_id: str):
        raw = store.get_schedule(schedule_id)
        if not raw:
            return {"deleted": False}
        sched = _sched.Schedule.from_dict(raw)
        if sched.provider == _sched.QCA_DEPLOYMENT and sched.deployment_id:
            try:
                _schedule_adapter(sched).archive_deployment(sched.deployment_id)
            except Exception as exc:  # noqa: BLE001
                return JSONResponse({"error": "cloud_schedule_failed", "message": str(exc)}, status_code=502)
        deleted = store.delete_schedule(schedule_id)
        sync_ok, sync_message = _push_schedule_state(sched, "operra: remove schedule") if deleted else (True, "")
        return {"deleted": deleted, "sync_ok": sync_ok, "sync_message": sync_message}

    def _register_skill_cloud(ws, name, instructions, old_sid):
        """默认注册为云端技能（上传拿 skill_id）；本地技能更新时同步更新云端：
        重新上传 + 删掉旧的。云端不可用则降级为纯内联（任务仍随人格用，取最新文本）。"""
        if not config.qca_connected(ws):
            return None
        try:
            adapter = dispatcher.registry.get()
            sid = adapter.upload_skill(name, instructions).get("id")
            if old_sid and sid and old_sid != sid:
                try:
                    adapter.delete_skill(old_sid)   # 旧版本同步删除，避免残留
                except Exception:  # noqa: BLE001
                    pass
            return sid
        except Exception:  # noqa: BLE001
            return None

    @app.post("/api/skills/register")
    def register_skill(body: SkillRegisterIn):
        """新增/更新一个技能（playbook）。**默认就注册为云端技能**，无需用户选择；
        同名即更新（本地改了内容会同步到云端：重传 + 删旧）。云端不可用时降级为纯内联。"""
        existing = resources.find(body.workspace_id, ResourceType.SKILL, body.name, body.project_id)
        old_sid = existing.payload.get("skill_id") if existing else None
        skill_id = _register_skill_cloud(body.workspace_id, body.name, body.instructions, old_sid)
        payload = {"instructions": body.instructions}
        if skill_id:
            payload["skill_id"] = skill_id
            payload["qca_type"] = "custom"
        if existing:
            resources.update(existing.id, payload)
            r = resources.get(existing.id)
        else:
            r = resources.add(body.workspace_id, ResourceType.SKILL, body.name, payload,
                              secret=False, project_id=body.project_id)
        _sync_skill_file(r)   # 正文落仓库 skills/<名>.md（文件为事实源，ADR-110）
        return {**_res_brief(r.masked()), "skill_id": skill_id}

    @app.post("/api/skills/upload")
    def upload_skill(body: SkillUploadIn):
        """上传一个**技能 zip 包**（含 SKILL.md + 可选脚本/模板）→ 注册到 QCA → 存 SKILL 资源。
        zip 技能是 QCA 原生能力，需已配 QCA PAT；name/description 由 QCA 从 SKILL.md 读出。"""
        import base64 as _b64
        if not config.qca_connected(body.workspace_id):
            return JSONResponse({"error": "no_pat", "message": "上传技能包需先在设置里填云端运行 Token"},
                                status_code=400)
        try:
            zip_bytes = _b64.b64decode(body.zip_b64, validate=True)
        except Exception:  # noqa: BLE001
            return JSONResponse({"error": "bad_b64", "message": "文件解码失败"}, status_code=400)
        if zip_bytes[:2] != b"PK":
            return JSONResponse({"error": "not_zip", "message": "只接受 .zip 技能包"}, status_code=400)
        if len(zip_bytes) > 5_242_880:
            return JSONResponse({"error": "too_big", "message": "技能包超过 5MB"}, status_code=400)
        try:
            up = dispatcher.registry.get().upload_skill_zip(zip_bytes)
        except Exception:  # noqa: BLE001
            return JSONResponse({"error": "upload_failed", "message": "技能上传失败，请稍后重试"},
                                status_code=502)
        name = up.get("name") or "技能"
        skill_id = up.get("id")
        # 同名即更新：删掉旧版本云端技能，避免残留
        existing = resources.find(body.workspace_id, ResourceType.SKILL, name, body.project_id)
        old_sid = existing.payload.get("skill_id") if existing else None
        if old_sid and old_sid != skill_id:
            try:
                dispatcher.registry.get().delete_skill(old_sid)
            except Exception:  # noqa: BLE001
                pass
        # zip 技能的正文在包里、按需加载；不重复塞进 instructions。
        payload = {"skill_id": skill_id, "qca_type": "custom"}
        if existing:
            resources.update(existing.id, payload)
            r = resources.get(existing.id)
        else:
            r = resources.add(body.workspace_id, ResourceType.SKILL, name, payload,
                              secret=False, project_id=body.project_id)
        return {**_res_brief(r.masked()), "skill_id": skill_id, "name": name}

    if _STATIC.exists():
        app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")

    # 静态前端零构建、随时在改 → 让浏览器每次都重新校验（配 etag 即未变就 304，便宜；改了立刻生效，免硬刷新）
    @app.middleware("http")
    async def _no_cache_static(request, call_next):
        resp = await call_next(request)
        if request.url.path.startswith("/static") or request.url.path == "/":
            resp.headers["Cache-Control"] = "no-cache, must-revalidate"
        return resp

    # 全量请求日志 + 未捕获异常带 traceback 落 log（出故障可回溯每个请求）
    @app.middleware("http")
    async def _access_log(request, call_next):
        import time as _t
        t0 = _t.monotonic()
        try:
            resp = await call_next(request)
        except Exception:  # noqa: BLE001
            dt = (_t.monotonic() - t0) * 1000
            log.exception("%s %s -> 500 (%.0fms) UNHANDLED", request.method, request.url.path, dt)
            return JSONResponse({"error": "internal", "message": "服务器内部错误（详见日志）"}, status_code=500)
        dt = (_t.monotonic() - t0) * 1000
        path = request.url.path
        if not path.startswith("/static"):   # 静态资源不刷屏
            lvl = log.warning if resp.status_code >= 500 else (log.info if resp.status_code >= 400 else log.debug)
            lvl("%s %s -> %s (%.0fms)", request.method, path, resp.status_code, dt)
        return resp

    log.info("app built (engine=%s, lui=%s, home=%s)", CLOUD_QCA, _lui_mode, root)
    app.state.store = store
    app.state.operator = operator
    app.state.dispatcher = dispatcher
    return app


def _reconcile_targets(tasks):
    """启动对账的孤儿任务 id；QUEUED 仍由 dispatch worker 兜底。"""
    return [t.id for t in tasks if t.status == TaskStatus.RUNNING]


def _reconnect_info(events, cursor: Optional[dict] = None) -> Optional[dict]:
    """从事件日志恢复最后一次云 Run 的 session、游标和已落盘 done 状态。"""
    dispatched = None
    for event in reversed(events or []):
        if event.type == EventType.RUN_DISPATCHED:
            payload = event.payload or {}
            run_id = payload.get("run_id", "")
            if payload.get("engine") == CLOUD_QCA and isinstance(run_id, str) and run_id.startswith("sess_"):
                dispatched = event
            break
    if dispatched is None:
        return None
    run_id = dispatched.payload["run_id"]
    info = {"engine": CLOUD_QCA, "run_id": run_id, "after_id": None,
            "completed": False, "completed_text": ""}
    for event in events or []:
        if event.seq <= dispatched.seq or event.type != EventType.RUN_EVENT:
            continue
        payload = event.payload or {}
        data = payload.get("data") or {}
        if data.get("run_id") and data.get("run_id") != run_id:
            continue
        if data.get("event_id"):
            info["after_id"] = str(data["event_id"])
        if payload.get("kind") == "done" and data.get("stop_reason") not in ("cancel", "error", "requires_action"):
            info["completed"] = True
            info["completed_text"] = payload.get("text") or ""
    cursor = cursor or {}
    if cursor.get("run_id") == run_id and cursor.get("event_id"):
        info["after_id"] = str(cursor["event_id"])
    return info


def _repo_slug(name: str) -> str:
    """项目名 → GitHub 仓库名（ASCII 安全）。中文名退化为 operra-项目 + 短哈希以保唯一可读。"""
    import re
    import hashlib
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", (name or "").strip()).strip("-._")
    if not s or not re.search(r"[A-Za-z0-9]", s):
        s = "operra-" + hashlib.sha1((name or "").encode()).hexdigest()[:8]
    return s[:90]


def _res_brief(r):
    payload = r.payload or {}
    has_auth = False
    # MCP 的鉴权头是 secret 级（Bearer token）——预览/列表里脱敏，不在 DOM/响应里泄漏明文
    if r.type == ResourceType.MCP:
        auth = (payload.get("headers") or {}).get("Authorization")
        has_auth = bool(auth)
        if auth:
            payload = {**payload, "headers": {**payload["headers"], "Authorization": "••••••"}}
    return {"id": r.id, "type": r.type.value, "name": r.name, "payload": payload,
            "secret": r.secret, "updated_at": r.updated_at, "has_auth": has_auth}


# 红点：任务到了一个「值得一看的歇脚状态」（有结果/需关注/已完成），且用户还没看过最新进度。
# 进行中/排队等过程态不亮红点（不打扰）；只在产出/收尾时提示一次。
_NOTEWORTHY = {VisibleBucket.READY, VisibleBucket.DONE,
               VisibleBucket.ERROR, VisibleBucket.ACTION_REQUIRED}


def _unseen(t) -> bool:
    return (bucket_of(t.status) in _NOTEWORTHY
            and bool(t.updated_at)
            and t.updated_at > (getattr(t, "seen_at", "") or ""))


def _encouragement(done_today: int, running: int, seed: str = "", lang: str = "zh") -> dict:
    """有温度的鼓励文案（不催促、只夸成果）。200+ 句语料库，按状态确定性选句。lang='en' 取英文池。"""
    from app.encouragement import pick
    return pick(done_today, running, seed, lang)


_BUCKET_LABEL_ZH = {
    "running": "执行中", "queued": "排队中", "triage": "分诊中",
    "ready": "有结果了", "action_required": "在等你回应",
    "done": "已完成", "error": "出错了", "draft": "草稿", "scheduled": "已定时",
}


def _task_one_liner(store, task_id: str) -> str:
    for e in reversed(store.get_events(task_id)):
        if e.type == EventType.ACTIVITY and e.payload.get("text"):
            return (e.payload["text"] or "")[:160]
    return ""


def _task_snapshot(store, t) -> dict:
    """Layer 1 窥视：结构化快照（ADR-118），供 Oopz 简报 + 前端任务卡。"""
    b = bucket_of(t.status).value
    return {
        "snapshot": True,
        "id": t.id,
        "title": t.title,
        "status": t.status.value,
        "bucket": b,
        "status_label": _BUCKET_LABEL_ZH.get(b, b),
        "one_liner": _task_one_liner(store, t.id) or "暂无进展记录",
        "unseen": _unseen(t),
        "updated_at": t.updated_at,
        "project_id": t.project_id,
    }


def _task_brief(t):
    return {
        "id": t.id, "title": t.title, "status": t.status.value,
        "bucket": bucket_of(t.status).value, "priority": t.priority,
        "updated_at": t.updated_at, "project_id": t.project_id,
        "qca_model": getattr(t, "qca_model", None) or "",
        "unseen": _unseen(t),
    }


_cached_app: Optional[FastAPI] = None


def get_app() -> FastAPI:
    """生产入口懒加载；单测请直接 `build_app(...)` 拿隔离实例。"""
    global _cached_app
    if _cached_app is None:
        _cached_app = build_app()
    return _cached_app


class _LazyApp:
    """延迟构建，避免 `import app.api.server` 时污染进程环境（单测 / 多实例）。"""

    async def __call__(self, scope, receive, send):
        await get_app()(scope, receive, send)

    def __getattr__(self, name):
        return getattr(get_app(), name)


# uvicorn / desktop 入口
app = _LazyApp()  # type: ignore[assignment]
